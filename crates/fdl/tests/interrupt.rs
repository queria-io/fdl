//! Interrupt a real writer without using external storage or credentials.
#![cfg(unix)]

use anyhow::{Result, ensure};
use axum::body::Bytes;
use axum::http::{HeaderMap, Method, StatusCode, Uri, header};
use axum::response::IntoResponse;
use serde_json::{Value, json};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::Duration;

#[tokio::test]
async fn signals_release_the_writer_before_exit() -> Result<()> {
    for signal in ["INT", "TERM"] {
        let state = Arc::new(Mutex::new(None::<Bytes>));
        let lock = state.clone();
        let (tx, mut rx) = tokio::sync::mpsc::channel(1);
        let app = axum::Router::new().fallback(
            move |method: Method, uri: Uri, headers: HeaderMap, body: Bytes| async move {
                if !uri.path().ends_with("/.fdl-publish.lock") {
                    // Hold the first read inside the critical section until cancelled.
                    tx.send(()).await.unwrap();
                    return std::future::pending().await;
                }
                if method == Method::PUT {
                    let first = lock.lock().unwrap().is_none();
                    if first && headers[header::IF_NONE_MATCH] != "*"
                        || !first && headers[header::IF_MATCH] != "\"owned\""
                    {
                        return StatusCode::PRECONDITION_FAILED.into_response();
                    }
                    *lock.lock().unwrap() = Some(body);
                    if first && signal == "TERM" {
                        // The server has claimed the lock, but the CLI has no reply yet.
                        tx.send(()).await.unwrap();
                        tokio::time::sleep(Duration::from_millis(200)).await;
                    }
                    return StatusCode::OK.into_response();
                }
                let body = lock.lock().unwrap().clone().unwrap();
                ([(header::ETAG, "\"owned\"")], body).into_response()
            },
        );
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
        let endpoint = format!("http://{}", listener.local_addr()?);
        let server = tokio::spawn(async move { axum::serve(listener, app).await });
        let tmp = tempfile::tempdir()?;
        let source = json!({
            "name":"test", "resources":[],
            "fdl:publish":{"test":{"url":format!("{endpoint}/bucket/"),"store":"s3://bucket/"}}
        });
        std::fs::write(
            tmp.path().join("datapackage.json"),
            serde_json::to_vec(&source)?,
        )?;
        let mut child = Command::new(env!("CARGO_BIN_EXE_fdl"))
            .arg("-C")
            .arg(tmp.path())
            .arg("repair")
            .env("AWS_ENDPOINT_URL", endpoint)
            .env("AWS_REGION", "us-east-1")
            .env("AWS_ACCESS_KEY_ID", "fixture")
            .env("AWS_SECRET_ACCESS_KEY", "fixture")
            .env("AWS_SESSION_TOKEN", "")
            .env("NO_PROXY", "127.0.0.1")
            .stderr(Stdio::piped())
            .spawn()?;
        let result = tokio::time::timeout(Duration::from_secs(20), async {
            loop {
                if child.try_wait()?.is_some() {
                    return anyhow::Ok(());
                }
                if rx.try_recv().is_ok() {
                    ensure!(
                        Command::new("kill")
                            .arg(format!("-{signal}"))
                            .arg(child.id().to_string())
                            .status()?
                            .success()
                    );
                }
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await;
        if !matches!(result, Ok(Ok(()))) {
            let _ = child.kill();
        }
        let output = child.wait_with_output()?;
        server.abort();
        result??;
        let error = String::from_utf8_lossy(&output.stderr);
        assert_eq!(
            output.status.code(),
            Some(1),
            "{signal} {} {error}",
            output.status
        );
        assert!(error.contains(&format!("SIG{signal}")), "{error}");
        let body = state.lock().unwrap().clone().unwrap();
        let released: Value = serde_json::from_slice(&body)?;
        assert_eq!(released["owner"], Value::Null);
        assert!(released["released"].is_string());
    }
    Ok(())
}
