//! `fdl serve`: answer requests for the folder of a host at its reader URL.

use crate::push::Host;
use crate::store::Store;
use anyhow::{Context, Result, bail};
use axum::Router;
use axum::body::Body;
use axum::extract::{Request, State};
use axum::http::{HeaderValue, StatusCode, Uri, header};
use axum::response::{IntoResponse, Redirect, Response};
use std::path::PathBuf;
use tower::ServiceExt;
use tower_http::cors::CorsLayer;
use tower_http::services::ServeDir;

#[derive(Clone)]
struct Site {
    folder: PathBuf,
    /// The path of the reader URL, with slashes at both ends.
    root: String,
}

/// Serve until the process is stopped. `ready` runs once requests are accepted.
pub async fn serve(host: &Host, ready: impl FnOnce()) -> Result<()> {
    let Store::Local(folder) = &host.store else {
        bail!("host {:?} is not a local folder", host.name);
    };
    let url = reqwest::Url::parse(&host.url)?;
    let address = url.host_str().unwrap_or_default();
    if url.scheme() != "http" || !matches!(address, "localhost" | "127.0.0.1" | "[::1]") {
        bail!(
            "{} is not on this computer, and the published files name that URL. Add a host for local use: fdl host add local http://localhost:8000/ <STORE>",
            host.url
        );
    }
    let port = url.port_or_known_default().unwrap_or(80);
    let listener = tokio::net::TcpListener::bind(format!("{address}:{port}"))
        .await
        .with_context(|| format!("cannot listen on {address}:{port}"))?;
    let site = Site {
        folder: folder.clone(),
        root: url.path().to_owned(),
    };
    let app = Router::new()
        .fallback(file)
        .with_state(site)
        .layer(CorsLayer::permissive());
    ready();
    Ok(axum::serve(listener, app).await?)
}

async fn file(State(site): State<Site>, request: Request) -> Response {
    let path = request.uri().path();
    let Some(key) = path.strip_prefix(&site.root) else {
        return if format!("{path}/") == site.root {
            Redirect::temporary(&site.root).into_response()
        } else {
            StatusCode::NOT_FOUND.into_response()
        };
    };
    let key = format!("/{key}");
    let (parts, _) = request.into_parts();
    let read = |key: String| {
        let mut request = Request::from_parts(parts.clone(), Body::empty());
        *request.uri_mut() = Uri::try_from(key).unwrap_or_default();
        ServeDir::new(&site.folder).oneshot(request)
    };
    let mut answer = read(key.clone()).await.into_response();
    // Iceberg readers ask for `namespaces`, whose listing is its index.html.
    if answer.status().is_redirection() && answer.headers().contains_key(header::LOCATION) {
        answer = read(format!("{key}/")).await.into_response();
    }
    // A new version must show at once.
    let fresh = HeaderValue::from_static("no-cache");
    answer.headers_mut().insert(header::CACHE_CONTROL, fresh);
    answer
}
