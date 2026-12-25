//! Files whose SHA-256 an S3 store keeps: those named after their content, and
//! the kept DuckLake catalogs.
//!
//! Each is sent in one request with its SHA-256, which the store compares with
//! what it receives and keeps with the object. So a server can tell that a file
//! is what its name says without reading it. A store has no such checksum of an
//! object that was sent in parts.

use crate::store::environment;
use anyhow::{Context, Result, bail, ensure};
use base64::prelude::{BASE64_STANDARD, Engine};
use opendal::Operator;
use reqsign_aws_v4::{Credential, RequestSigner, StaticCredentialProvider};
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
    let mut request = request(op, Method::HEAD, key).await?;
    let headers = request.headers_mut();
    headers.insert("x-amz-checksum-mode", "ENABLED".parse()?);
    let response = send(request).await?;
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
    let file = tokio::fs::File::open(path).await?;
    let bytes = file.metadata().await?.len();
    if bytes > LIMIT {
        bail!("{} is larger than 5 GiB", path.display());
    }
    let mut request = request(op, Method::PUT, key).await?;
    let headers = request.headers_mut();
    let checksum = BASE64_STANDARD.encode(hex::decode(hash)?);
    headers.insert(CHECKSUM, checksum.parse()?);
    headers.insert("x-amz-content-sha256", hash.parse()?);
    headers.insert("content-length", bytes.into());
    let mediatype = mediatype.unwrap_or("application/octet-stream");
    headers.insert("content-type", mediatype.parse()?);
    *request.body_mut() = Some(file.into());
    let response = send(request).await?;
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

async fn send(request: Request) -> Result<reqwest::Response> {
    let mut credentials = StaticCredentialProvider::new(
        &environment("AWS_ACCESS_KEY_ID")?,
        &environment("AWS_SECRET_ACCESS_KEY")?,
    );
    if let Ok(token) = environment("AWS_SESSION_TOKEN") {
        credentials = credentials.with_session_token(&token);
    }
    let signer = RequestSigner::new("s3", &environment("AWS_REGION")?);
    let signer = Signer::<Credential>::new(reqsign_core::Context::new(), credentials, signer);
    let (mut parts, body) = http::Request::try_from(request)?.into_parts();
    signer.sign(&mut parts, None).await?;
    let request = http::Request::from_parts(parts, body);
    CLIENT
        .execute(request.try_into()?)
        .await
        .context("request to the store failed")
}
