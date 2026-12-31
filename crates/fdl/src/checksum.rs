//! Files whose SHA-256 an S3 store keeps: those named after their content, and
//! the kept DuckLake catalogs.
//!
//! Each is sent in one request with its SHA-256, which the store compares with
//! what it receives and keeps with the object. So a server can tell that a file
//! is what its name says without reading it. A store has no such checksum of an
//! object that was sent in parts.

use crate::credentials::Current;
use crate::store::{RETRIES, environment, note_retry};
use anyhow::{Context, Result, bail, ensure};
use base64::prelude::{BASE64_STANDARD, Engine};
use opendal::Operator;
use reqsign_aws_v4::{Credential, RequestSigner};
use reqsign_core::Signer;
use reqwest::{Client, Method, Request, StatusCode, Url};
use std::path::Path;
use std::sync::LazyLock;
use std::time::Duration;

/// The most that S3 takes in one request.
const LIMIT: u64 = 5 * 1024 * 1024 * 1024;
const CHECKSUM: &str = "x-amz-checksum-sha256";

static CLIENT: LazyLock<Client> = LazyLock::new(Client::new);

/// The SHA-256 of a file with this name: `assets/<SHA-256>`.
pub fn named(key: &str) -> Option<&str> {
    let hash = key.strip_prefix("assets/")?;
    (hash.len() == 64 && hash.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')))
        .then_some(hash)
}

/// The SHA-256 that the store keeps with an object, if it has both.
pub async fn recorded(op: &Operator, key: &str) -> Result<Option<String>> {
    let response = send(async || {
        let mut request = request(op, Method::HEAD, key).await?;
        let headers = request.headers_mut();
        headers.insert("x-amz-checksum-mode", "ENABLED".parse()?);
        Ok(request)
    })
    .await?;
    if response.status() == StatusCode::NOT_FOUND {
        return Ok(None);
    }
    let status = response.status();
    ensure!(status.is_success(), "cannot look up {key}: {status}");
    let Some(checksum) = response.headers().get(CHECKSUM) else {
        return Ok(None);
    };
    // Sent in parts, it is a checksum of checksums: `<base64>-<parts>`.
    let bytes = BASE64_STANDARD.decode(checksum);
    Ok(bytes.ok().map(hex::encode))
}

/// Write an object, also over one of the same name, which has the same content.
pub async fn upload(
    op: &Operator,
    key: &str,
    path: &Path,
    hash: &str,
    mediatype: Option<&str>,
) -> Result<()> {
    let _permit = crate::store::writing().await;
    let bytes = tokio::fs::metadata(path).await?.len();
    if bytes > LIMIT {
        bail!("{} is larger than 5 GiB", path.display());
    }
    let checksum = BASE64_STANDARD.encode(hex::decode(hash)?);
    let mediatype = mediatype.unwrap_or("application/octet-stream");
    let response = send(async || {
        let mut request = request(op, Method::PUT, key).await?;
        let headers = request.headers_mut();
        headers.insert(CHECKSUM, checksum.parse()?);
        headers.insert("x-amz-content-sha256", hash.parse()?);
        headers.insert("content-length", bytes.into());
        headers.insert("content-type", mediatype.parse()?);
        *request.body_mut() = Some(tokio::fs::File::open(path).await?.into());
        Ok(request)
    })
    .await?;
    let status = response.status();
    if !status.is_success() {
        // The rest of the body can repeat the signed headers.
        let body = response.text().await.unwrap_or_default();
        let part = |tag: &str| {
            let (_, rest) = body.split_once(&format!("<{tag}>"))?;
            Some(rest.split_once("</")?.0.to_owned())
        };
        let reason: Vec<_> = ["Code", "Message"].into_iter().filter_map(part).collect();
        bail!("cannot write {key}: {status} {}", reason.join(": "));
    }
    Ok(())
}

async fn request(op: &Operator, method: Method, key: &str) -> Result<Request> {
    // The URL that OpenDAL makes of the endpoint, bucket and prefix.
    let signed = op.presign_stat(key, Duration::from_secs(60)).await?;
    let mut url = Url::parse(&signed.uri().to_string())?;
    url.set_query(None);
    Ok(Request::new(method, url))
}

type Sent = reqwest::Result<reqwest::Response>;

async fn send(make: impl AsyncFn() -> Result<Request>) -> Result<reqwest::Response> {
    retry(async || send_once(make().await?).await).await
}

/// Like `store::retrying`, with the same waits, for requests that OpenDAL does not send.
async fn retry(send: impl AsyncFn() -> Result<Sent>) -> Result<reqwest::Response> {
    let mut tries = 0;
    loop {
        let sent = send().await?;
        let reason = match &sent {
            // R2 answers 499 when a connection breaks.
            Ok(response) => match response.status().as_u16() {
                status @ (408 | 409 | 429 | 499 | 500 | 502..=504) => Some(status.to_string()),
                _ => None,
            },
            Err(_) => Some("no answer".into()),
        };
        let Some(reason) = reason.filter(|_| tries < RETRIES) else {
            return sent.context("request to the store failed");
        };
        let wait = Duration::from_secs(1 << tries);
        note_retry(wait, &reason);
        tokio::time::sleep(wait).await;
        tries += 1;
    }
}

async fn send_once(request: Request) -> Result<Sent> {
    let signer = RequestSigner::new("s3", &environment("AWS_REGION")?);
    let signer = Signer::<Credential>::new(reqsign_core::Context::new(), Current, signer);
    let (mut parts, body) = http::Request::try_from(request)?.into_parts();
    signer.sign(&mut parts, None).await?;
    let request = http::Request::from_parts(parts, body);
    Ok(CLIENT.execute(request.try_into()?).await)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};

    #[tokio::test(flavor = "current_thread")]
    async fn a_file_is_sent_again_as_a_whole() -> Result<()> {
        let file = tempfile::NamedTempFile::new()?;
        std::fs::write(file.path(), "content")?;
        let listener = std::net::TcpListener::bind("127.0.0.1:0")?;
        let url = Url::parse(&format!("http://{}/file", listener.local_addr()?))?;
        let server = std::thread::spawn(move || -> Result<()> {
            for answer in ["", "499 Client Disconnect", "200 OK"] {
                let (mut stream, _) = listener.accept()?;
                stream.set_read_timeout(Some(Duration::from_secs(10)))?;
                let mut request = Vec::new();
                while !request.ends_with(b"\r\n\r\ncontent") {
                    let mut byte = [0];
                    stream.read_exact(&mut byte)?;
                    request.push(byte[0]);
                }
                if !answer.is_empty() {
                    let headers = "Content-Length: 0\r\nConnection: close";
                    write!(stream, "HTTP/1.1 {answer}\r\n{headers}\r\n\r\n")?;
                }
            }
            Ok(())
        });
        let response = retry(async || {
            let body = tokio::fs::File::open(file.path()).await?;
            let request = CLIENT.put(url.clone()).header("content-length", 7);
            Ok(request.body(body).send().await)
        })
        .await?;
        server.join().unwrap()?;
        assert_eq!(response.status(), StatusCode::OK);
        Ok(())
    }
}
