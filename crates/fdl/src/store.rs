//! Relative object keys and writer exclusion shared by push, publish, repair and expire.

use crate::credentials::Current;
use crate::disk::inside;
use crate::sql::sql_string;
use anyhow::{Context, Result, bail, ensure};
use opendal::{
    ErrorKind, Operator,
    layers::{RetryEvent, RetryLayer},
    services::S3,
};
use reqsign_aws_v4::Credential;
use reqsign_core::ProvideCredentialChain;
use sha2::{Digest, Sha256};
use std::{
    env, fs,
    io::{ErrorKind as IoKind, Read, Write},
    path::{Path, PathBuf},
    sync::Arc,
    time::Duration,
};

use tokio::sync::{OwnedRwLockReadGuard, RwLock, oneshot};

pub enum Store {
    Local(PathBuf),
    S3(Operator),
}

// Install listeners before trying to claim the lock. Do not drop a pending
// conditional PUT: the store may already have applied it.
#[cfg(unix)]
fn interrupt() -> std::io::Result<impl Future<Output = &'static str>> {
    use tokio::signal::unix::{SignalKind, signal};
    let mut int = signal(SignalKind::interrupt())?;
    let mut term = signal(SignalKind::terminate())?;
    Ok(async move {
        tokio::select! {
            _ = int.recv() => "SIGINT",
            _ = term.recv() => "SIGTERM",
        }
    })
}

#[cfg(windows)]
fn interrupt() -> std::io::Result<impl Future<Output = &'static str>> {
    let mut ctrl_c = tokio::signal::windows::ctrl_c()?;
    let mut ctrl_break = tokio::signal::windows::ctrl_break()?;
    Ok(async move {
        tokio::select! {
            _ = ctrl_c.recv() => "Ctrl+C",
            _ = ctrl_break.recv() => "Ctrl+Break",
        }
    })
}

tokio::task_local! {
    // Shared permits protect already-started writes. The lock maintenance
    // task is outside this scope so it can still renew and release.
    static WRITES: Arc<RwLock<()>>;
}

pub async fn writing() -> Option<OwnedRwLockReadGuard<()>> {
    let gate = WRITES.try_with(Arc::clone).ok()?;
    // Even a loop of purely synchronous local writes must poll signals.
    tokio::task::yield_now().await;
    Some(gate.read_owned().await)
}

async fn drain_on_stop<T>(
    stop: oneshot::Receiver<()>,
    work: impl Future<Output = Result<T>>,
) -> Result<T> {
    let gate = Arc::new(RwLock::new(()));
    tokio::select! {
        biased;
        _ = async {
            let _ = stop.await;
            // Tokio queues this exclusive permit before new writes.
            let _drained = gate.write().await;
        } => bail!("writer interrupted"),
        result = WRITES.scope(gate.clone(), Box::pin(work)) => result,
    }
}

fn json_cache_control(key: &str) -> &'static str {
    match key {
        "datapackage.json" | crate::manifest::HEAD | WRITER => "no-cache",
        "rest/v1/config" => "max-age=60",
        // Every other published object is immutable once written.
        _ => "max-age=31536000, immutable",
    }
}

pub struct Object {
    pub bytes: Vec<u8>,
    pub etag: Option<String>,
}

const WRITER: &str = ".fdl-publish.lock";

const HEARTBEAT: Duration = Duration::from_secs(10);

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct Writer {
    owner: String,
    acquired_at: String,
    source: String,
    heartbeat: u64,
}

impl Writer {
    fn new() -> Self {
        // The object may be public. Never include usernames, paths or command arguments.
        let origin = environment("FDL_WRITER_ID")
            .or_else(|_| environment("GITHUB_RUN_ID").map(|id| format!("run-{id}")))
            .unwrap_or_else(|_| env::consts::OS.to_owned());
        Self {
            owner: uuid::Uuid::now_v7().to_string(),
            acquired_at: chrono::Utc::now().to_rfc3339(),
            source: format!("{origin} pid {}", std::process::id()),
            heartbeat: 0,
        }
    }
}

fn lock_status(object: &Object) -> Result<String> {
    let value: serde_json::Value = serde_json::from_slice(&object.bytes)?;
    if value.get("owner").is_some_and(serde_json::Value::is_null) {
        return Ok(format!("{WRITER} is free"));
    }
    let owner = value["owner"].as_str().context("invalid writer lock")?;
    let acquired = value["acquiredAt"].as_str().unwrap_or("unknown");
    let source = value["source"].as_str().unwrap_or("unknown");
    Ok(format!(
        "{WRITER} owner {owner:?}, acquired {acquired:?}, source {source:?}"
    ))
}

struct Lock(PathBuf);
impl Drop for Lock {
    fn drop(&mut self) {
        if let Err(e) = fs::remove_file(&self.0) {
            eprintln!("warning: cannot release {}: {e}", self.0.display());
        }
    }
}

pub fn check_key(key: &str) -> Result<()> {
    ensure!(
        !key.contains(['\\', '\0'])
            && inside(key)
            && !key.split('/').any(|p| matches!(p, "" | ".")),
        "invalid relative object key {key:?}"
    );
    Ok(())
}

fn s3_location(value: &str) -> Result<(&str, &str)> {
    let (bucket, root) = value.split_once('/').unwrap_or((value, ""));
    ensure!(
        !bucket.is_empty()
            && bucket
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b".-_".contains(&b))
            && !matches!(bucket, "." | ".."),
        "expected s3://<bucket>/<prefix>/"
    );
    ensure!(
        !root.contains(['?', '#']),
        "S3 store must not include a query or fragment"
    );
    if !root.is_empty() {
        check_key(root.strip_suffix('/').unwrap_or(root))?;
    }
    Ok((bucket, root))
}

pub fn environment(name: &str) -> Result<String> {
    env::var(name)
        .ok()
        .filter(|s| !s.is_empty())
        .with_context(|| format!("set {name} for an S3 store"))
}

/// SQL that lets DuckDB read an S3 store with the same settings.
pub fn duckdb_secret(credential: &Credential) -> Result<String> {
    let mut options = vec!["TYPE s3".to_owned(), "URL_STYLE 'path'".to_owned()];
    let mut set = |name: &str, value: &str| options.push(format!("{name} {}", sql_string(value)));
    set("KEY_ID", &credential.access_key_id);
    set("SECRET", &credential.secret_access_key);
    set("REGION", &environment("AWS_REGION")?);
    if let Some(token) = &credential.session_token {
        set("SESSION_TOKEN", token);
    }
    if let Ok(endpoint) = environment("AWS_ENDPOINT_URL") {
        let plain = endpoint.strip_prefix("http://");
        let host = plain.unwrap_or(endpoint.trim_start_matches("https://"));
        set("ENDPOINT", host.trim_end_matches('/'));
        set("USE_SSL", if plain.is_some() { "false" } else { "true" });
    }
    Ok(format!("CREATE SECRET ({})", options.join(", ")))
}

/// Try a request again when the connection breaks or the server is busy: waits of
/// 1, 2, 4, 8 and 16 seconds. This includes conditional writes. If the store made
/// such a write but its answer was lost, the next try fails the condition, as if
/// another run had been first: see `Store::is_ours`.
pub fn retrying(op: Operator, times: usize) -> Operator {
    let notify = |event: RetryEvent<'_>| note_retry(event.retry_after, &event.err.kind());
    let layer = RetryLayer::new().with_max_times(times);
    op.layer(layer.with_notify(notify))
}

pub const RETRIES: usize = 5;

/// The wait is long enough to look like a hang.
pub fn note_retry(wait: Duration, reason: &dyn std::fmt::Display) {
    let wait = wait.as_secs();
    eprintln!("warning: a request failed ({reason}), trying again in {wait} s");
}

fn conditional(result: opendal::Result<opendal::Metadata>, key: &str) -> Result<bool> {
    match result {
        Ok(_) => Ok(true),
        Err(e) if e.kind() == ErrorKind::ConditionNotMatch => Ok(false),
        Err(e) => Err(e).with_context(|| {
            format!(
                "conditional PUT failed for {key}; store must support If-Match and If-None-Match"
            )
        }),
    }
}

/// Match ordinary file creation permissions (subject to the user's umask)
/// so a separate static server can read the published files.
#[cfg(unix)]
fn temporary(dir: &Path) -> std::io::Result<tempfile::NamedTempFile> {
    use std::os::unix::fs::PermissionsExt;
    let mode = fs::Permissions::from_mode(0o666);
    tempfile::Builder::new().permissions(mode).tempfile_in(dir)
}

#[cfg(not(unix))]
fn temporary(dir: &Path) -> std::io::Result<tempfile::NamedTempFile> {
    tempfile::NamedTempFile::new_in(dir)
}

fn atomic(
    path: &Path,
    replace: bool,
    write: impl FnOnce(&mut fs::File) -> Result<()>,
) -> Result<bool> {
    let parent = path.parent().context("missing store directory")?;
    fs::create_dir_all(parent)?;
    let mut tmp = temporary(parent)?;
    write(tmp.as_file_mut())?;
    if replace {
        tmp.persist(path)?;
        return Ok(true);
    }
    match tmp.persist_noclobber(path) {
        Ok(_) => Ok(true),
        Err(e) if e.error.kind() == IoKind::AlreadyExists => Ok(false),
        Err(e) => Err(e.into()),
    }
}

fn absent(result: std::io::Result<()>) -> Result<()> {
    match result {
        Err(e) if e.kind() != IoKind::NotFound => Err(e.into()),
        _ => Ok(()),
    }
}

/// Check a store in datapackage.json without opening it.
pub fn check_location(value: &str) -> Result<()> {
    match value.split_once("://") {
        Some(("s3", location)) => s3_location(location).map(drop),
        Some(_) => bail!("the store must be a folder or s3://<bucket>/<prefix>/"),
        None if value.is_empty() => bail!("the store must not be empty"),
        None => Ok(()),
    }
}

impl Store {
    pub async fn open(root: &Path, value: &str) -> Result<Self> {
        Self::open_with(root, value, RETRIES).await
    }

    pub async fn open_with(root: &Path, value: &str, retries: usize) -> Result<Self> {
        let Some(s3) = value.strip_prefix("s3://") else {
            ensure!(
                !value.is_empty() && !value.contains("://"),
                "store must be a local folder or s3://<bucket>/<prefix>/"
            );
            return Ok(Self::Local(root.join(value)));
        };
        let (bucket, prefix) = s3_location(s3)?;
        let region = environment("AWS_REGION")?;
        // A failure inside a request does not say why.
        crate::credentials::current().await?;
        opendal::install_default();
        let mut builder = S3::default()
            .bucket(bucket)
            .root(prefix)
            .disable_config_load()
            .disable_ec2_metadata()
            .region(&region)
            .credential_provider_chain(ProvideCredentialChain::new().push(Current));
        if let Ok(endpoint) = environment("AWS_ENDPOINT_URL") {
            builder = builder.endpoint(&endpoint);
        }
        Ok(Self::S3(retrying(Operator::new(builder)?, retries)))
    }

    /// Updating the version list with If-Match alone cannot protect a pushed
    /// commit that has no entry yet. Serialize all writers on the host.
    pub async fn exclusive<T>(&self, work: impl Future<Output = Result<T>>) -> Result<T> {
        let signal = interrupt()?;
        let (cancel, stop) = oneshot::channel();
        let mut operation = Box::pin(self.locked(stop, work));
        tokio::select! {
            biased;
            reason = signal => {
                let _ = cancel.send(());
                operation.await.with_context(|| format!("interrupted by {reason}"))?;
                bail!("interrupted by {reason}")
            }
            result = &mut operation => result,
        }
    }

    async fn locked<T>(
        &self,
        mut stop: oneshot::Receiver<()>,
        work: impl Future<Output = Result<T>>,
    ) -> Result<T> {
        match self {
            Self::Local(root) => {
                fs::create_dir_all(root)?;
                let path = root.join(WRITER);
                for _ in 0..100 {
                    ensure!(stop.try_recv().is_err(), "writer interrupted");
                    match fs::File::create_new(&path) {
                        Ok(_) => {
                            let _guard = Lock(path);
                            return drain_on_stop(stop, work).await;
                        }
                        Err(e) if e.kind() == IoKind::AlreadyExists => {
                            tokio::time::sleep(Duration::from_millis(50)).await
                        }
                        Err(e) => return Err(e.into()),
                    }
                }
                bail!("timed out waiting for {}", path.display())
            }
            Self::S3(op) => {
                // The independent task owns acquisition and release. Dropping
                // the caller at *any* await closes the channel, even during PUT.
                let store = Self::S3(op.clone());
                let (ready, mut acquired) = tokio::sync::oneshot::channel();
                let (guard, mut finished) = tokio::sync::oneshot::channel::<()>();
                let mut task = tokio::spawn(async move {
                    let mut writer = Writer::new();
                    let mut delay = Duration::from_millis(50);
                    for attempt in 0..12 {
                        if ready.is_closed() {
                            return Ok(());
                        }
                        match store.claim(&writer).await {
                            Ok(true) => break,
                            Ok(false) if attempt < 11 => {
                                tokio::time::sleep(delay).await;
                                delay = (delay * 2).min(Duration::from_secs(1));
                            }
                            Ok(false) => {
                                let status = match store.read(WRITER).await? {
                                    Some(lock) => lock_status(&lock)?,
                                    None => format!("{WRITER} disappeared"),
                                };
                                bail!(
                                    "{status}; retry after the writer finishes or inspect with fdl unlock"
                                )
                            }
                            Err(e) => {
                                // A PUT can succeed while its response is lost.
                                // release checks both the owner and the ETag.
                                let _ = store.release(&writer.owner).await;
                                return Err(e);
                            }
                        }
                    }
                    let _ = ready.send(());
                    loop {
                        tokio::select! {
                            _ = &mut finished => break,
                            _ = tokio::time::sleep(HEARTBEAT) => {
                                store.heartbeat(&mut writer).await?;
                            }
                        }
                    }
                    store
                        .release(&writer.owner)
                        .await
                        .context("failed to release the host writer lock")
                });
                let ready = tokio::select! {
                    biased;
                    _ = &mut stop => {
                        drop(acquired);
                        drop(guard);
                        task.await??;
                        bail!("writer interrupted");
                    }
                    ready = &mut acquired => ready,
                };
                if ready.is_err() {
                    task.await??;
                    bail!("writer stopped before acquiring {WRITER}");
                }
                let result = tokio::select! {
                    biased;
                    stopped = &mut task => {
                        stopped??;
                        bail!("writer stopped before finishing the operation");
                    }
                    result = Box::pin(drain_on_stop(stop, work)) => result,
                };
                drop(guard);
                let released = task.await?;
                if let Err(e) = released {
                    return match result {
                        Err(cause) => Err(cause.context(format!("{e:#}"))),
                        Ok(_) => Err(e),
                    };
                }
                result
            }
        }
    }

    // A unique owner lets a retried PUT recognize its own lost response.
    // Never steal by timeout: another writer might still be deleting data.
    async fn claim(&self, writer: &Writer) -> Result<bool> {
        let claim = serde_json::to_vec(writer)?;
        if self.create(WRITER, claim.clone()).await? {
            return Ok(true);
        }
        let object = self
            .read(WRITER)
            .await?
            .context("writer lock disappeared")?;
        let value: serde_json::Value = serde_json::from_slice(&object.bytes)?;
        Ok(value.get("owner").is_some_and(serde_json::Value::is_null)
            && self.replace(WRITER, claim, object.etag.as_deref()).await?)
    }

    async fn heartbeat(&self, writer: &mut Writer) -> Result<()> {
        let object = self.read(WRITER).await?.context("missing writer lock")?;
        let value: serde_json::Value = serde_json::from_slice(&object.bytes)?;
        writer.heartbeat += 1;
        ensure!(
            value["owner"] == writer.owner
                && self
                    .replace(WRITER, serde_json::to_vec(writer)?, object.etag.as_deref())
                    .await?,
            "writer lock changed during heartbeat"
        );
        Ok(())
    }

    /// Absence of a heartbeat cannot prove that a remote writer has stopped.
    /// Require the operator to confirm the exact owner, then veto recovery if
    /// the lock changes (including any heartbeat) during the observation.
    pub async fn unlock(&self, stopped_owner: Option<uuid::Uuid>) -> Result<String> {
        ensure!(
            matches!(self, Self::S3(_)),
            "fdl unlock requires an S3 host"
        );
        self.observe_lock(stopped_owner, async |duration| {
            tokio::time::sleep(duration).await
        })
        .await
    }

    async fn observe_lock(
        &self,
        stopped_owner: Option<uuid::Uuid>,
        wait: impl AsyncFnOnce(Duration),
    ) -> Result<String> {
        let Some(observed) = self.read(WRITER).await? else {
            ensure!(stopped_owner.is_none(), "missing writer lock");
            return Ok(format!("{WRITER} is absent"));
        };
        let status = lock_status(&observed)?;
        let Some(owner) = stopped_owner else {
            return Ok(status);
        };
        let owner = owner.to_string();
        let value: serde_json::Value = serde_json::from_slice(&observed.bytes)?;
        ensure!(value["owner"] == owner, "owner does not match: {status}");
        eprintln!("{status}; checking for activity for 30 seconds");
        wait(HEARTBEAT * 3).await;
        // Never re-read and substitute the latest ETag here.
        self.release_observed(&owner, &observed).await?;
        Ok(format!("released {WRITER} for {owner}"))
    }

    async fn release(&self, owner: &str) -> Result<()> {
        let object = self.read(WRITER).await?.context("missing writer lock")?;
        self.release_observed(owner, &object).await
    }

    async fn release_observed(&self, owner: &str, object: &Object) -> Result<()> {
        let value: serde_json::Value = serde_json::from_slice(&object.bytes)?;
        // Each released state has its own ETag. An old request cannot
        // claim a later free state or release another writer's lock.
        let free = serde_json::to_vec(&serde_json::json!({"owner": null, "released": owner}))?;
        ensure!(
            value["owner"] == owner && self.replace(WRITER, free, object.etag.as_deref()).await?,
            "writer lock changed"
        );
        Ok(())
    }

    pub async fn read(&self, key: &str) -> Result<Option<Object>> {
        check_key(key)?;
        match self {
            Self::Local(root) => match fs::read(root.join(key)) {
                Ok(bytes) => Ok(Some(Object { bytes, etag: None })),
                Err(e) if e.kind() == IoKind::NotFound => Ok(None),
                Err(e) => Err(e.into()),
            },
            Self::S3(op) => {
                // A concurrent replacement between HEAD and GET must never pair
                // old bytes with a new token (or the other way around).
                for _ in 0..=5 {
                    let meta = match op.stat(key).await {
                        Ok(m) => m,
                        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
                        Err(e) => return Err(e.into()),
                    };
                    let etag = meta
                        .etag()
                        .filter(|v| !v.is_empty())
                        .context("store returned no ETag for conditional read")?;
                    match op.read_with(key).if_match(etag).await {
                        Ok(data) => {
                            return Ok(Some(Object {
                                bytes: data.to_vec(),
                                etag: Some(etag.into()),
                            }));
                        }
                        Err(e) if e.kind() == ErrorKind::ConditionNotMatch => continue,
                        Err(e) => return Err(e.into()),
                    }
                }
                bail!("object changed repeatedly while reading {key}")
            }
        }
    }

    pub async fn create(&self, key: &str, bytes: Vec<u8>) -> Result<bool> {
        let _permit = writing().await;
        check_key(key)?;
        match self {
            Self::Local(root) => atomic(&root.join(key), false, |f| Ok(f.write_all(&bytes)?)),
            Self::S3(op) => {
                let written = op
                    .write_with(key, bytes.clone())
                    .content_type("application/json")
                    .cache_control(json_cache_control(key))
                    .if_not_exists(true)
                    .await;
                Ok(conditional(written, key)? || self.is_ours(key, &bytes).await?)
            }
        }
    }

    /// Whether an object that a conditional write found is what it was to write:
    /// an earlier try can have written it, whose answer was lost.
    async fn is_ours(&self, key: &str, bytes: &[u8]) -> Result<bool> {
        Ok(self.read(key).await?.is_some_and(|o| o.bytes == bytes))
    }

    pub async fn replace(&self, key: &str, bytes: Vec<u8>, etag: Option<&str>) -> Result<bool> {
        let _permit = writing().await;
        check_key(key)?;
        match self {
            Self::Local(root) => atomic(&root.join(key), true, |f| Ok(f.write_all(&bytes)?)),
            Self::S3(op) => {
                let written = op
                    .write_with(key, bytes.clone())
                    .content_type("application/json")
                    .cache_control(json_cache_control(key))
                    .if_match(etag.context("cannot replace without ETag")?)
                    .await;
                Ok(conditional(written, key)? || self.is_ours(key, &bytes).await?)
            }
        }
    }

    /// Delete an object. One that is not there counts as deleted.
    pub async fn delete(&self, key: &str) -> Result<()> {
        let _permit = writing().await;
        check_key(key)?;
        match self {
            Self::Local(root) => absent(fs::remove_file(root.join(key))),
            Self::S3(op) => Ok(op.delete(key).await?),
        }
    }

    /// Delete everything under a directory, whose key ends with a slash.
    pub async fn delete_dir(&self, dir: &str) -> Result<()> {
        let _permit = writing().await;
        check_key(dir.strip_suffix('/').context("directory without a slash")?)?;
        match self {
            Self::Local(root) => absent(fs::remove_dir_all(root.join(dir))),
            Self::S3(op) => Ok(op.delete_with(dir).recursive(true).await?),
        }
    }

    /// Names directly under a directory (`""` for the store root, or ending with `/`).
    pub async fn list(&self, dir: &str) -> Result<Vec<String>> {
        if !dir.is_empty() {
            check_key(dir.strip_suffix('/').context("directory without a slash")?)?;
        }
        let mut names = Vec::new();
        match self {
            Self::Local(root) => {
                let target = if dir.is_empty() {
                    root.to_path_buf()
                } else {
                    root.join(dir)
                };
                match fs::read_dir(target) {
                    Ok(entries) => {
                        for entry in entries {
                            names.push(entry?.file_name().to_string_lossy().into_owned());
                        }
                    }
                    Err(e) if e.kind() == IoKind::NotFound => {}
                    Err(e) => return Err(e.into()),
                }
            }
            Self::S3(op) => {
                for entry in op.list(dir).await? {
                    if entry.path() != dir && !["", "/"].contains(&entry.path()) {
                        names.push(entry.name().to_owned());
                    }
                }
            }
        }
        names.sort();
        Ok(names)
    }

    /// None means absent. For DuckLake files a HEAD alone is sufficient.
    pub async fn matches(&self, key: &str, hash: Option<&str>, bytes: u64) -> Result<Option<bool>> {
        if let Some(expected) = hash {
            return Ok(self.hash(key).await?.map(|found| found == expected));
        }
        check_key(key)?;
        let found = match self {
            Self::Local(root) => match fs::metadata(root.join(key)) {
                Ok(file) => file.len(),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
                Err(e) => return Err(e.into()),
            },
            Self::S3(op) => match op.stat(key).await {
                Ok(object) => object.content_length(),
                Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
                Err(e) => return Err(e.into()),
            },
        };
        Ok(Some(found == bytes))
    }

    /// The hash of an object as manifests write it. Reads all of the object.
    pub async fn hash(&self, key: &str) -> Result<Option<String>> {
        check_key(key)?;
        match self {
            Self::Local(root) => {
                let path = root.join(key);
                if !path.try_exists()? {
                    return Ok(None);
                }
                let hash = crate::disk::sha256_file(&path)?;
                Ok(Some(format!("sha256:{hash}")))
            }
            Self::S3(op) => {
                let stat = match op.stat(key).await {
                    Ok(m) => m,
                    Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
                    Err(e) => return Err(e.into()),
                };
                let mut sha = Sha256::new();
                let reader = op
                    .reader_with(key)
                    .if_match(stat.etag().context("missing data ETag")?)
                    .await?;
                let mut start = 0;
                while start < stat.content_length() {
                    let end = stat.content_length().min(start + CHUNK as u64);
                    let data = reader.read(start..end).await?;
                    ensure!(
                        data.len() as u64 == end - start,
                        "incomplete range for {key}"
                    );
                    sha.update(data.to_bytes());
                    start = end;
                }
                Ok(Some(format!("sha256:{:x}", sha.finalize())))
            }
        }
    }

    /// Create an object from a file. The media type is for readers over HTTP.
    pub async fn upload(&self, key: &str, path: &Path, mediatype: Option<&str>) -> Result<bool> {
        check_key(key)?;
        if key.ends_with(".json") {
            return self.create(key, fs::read(path)?).await;
        }
        let _permit = writing().await;
        match self {
            Self::Local(root) => atomic(&root.join(key), false, |out| {
                std::io::copy(&mut fs::File::open(path)?, out)?;
                Ok(())
            }),
            Self::S3(op) => {
                let mut file = fs::File::open(path)?;
                let len = file.metadata()?.len();
                let mediatype = mediatype.unwrap_or("application/octet-stream");
                if len <= CHUNK as u64 {
                    return conditional(
                        op.write_with(key, fs::read(path)?)
                            .content_type(mediatype)
                            .if_not_exists(true)
                            .await,
                        key,
                    );
                }
                let chunk = CHUNK.max(len.div_ceil(10_000) as usize);
                let writer = op.writer_with(key).chunk(chunk).if_not_exists(true);
                let mut writer = writer.content_type(mediatype).await?;
                let result = async {
                    let mut remaining = len;
                    while remaining > 0 {
                        let mut buf = vec![0; remaining.min(chunk as u64) as usize];
                        file.read_exact(&mut buf)?;
                        remaining -= buf.len() as u64;
                        writer.write(buf).await?;
                    }
                    match writer.close().await {
                        // An earlier try can have finished the upload, which is gone then.
                        // Callers check what is there.
                        Err(e) if e.kind() == ErrorKind::NotFound => Ok(false),
                        closed => conditional(closed, key),
                    }
                }
                .await;
                if !matches!(result, Ok(true)) {
                    let _ = writer.abort().await;
                }
                result
            }
        }
    }
}

const CHUNK: usize = 16 * 1024 * 1024;

#[cfg(test)]
mod tests {
    use super::*;
    #[tokio::test]
    async fn stores_and_keys() {
        let base = Path::new("project");
        assert!(
            matches!(Store::open(base,"site").await.unwrap(),Store::Local(p) if p==base.join("site"))
        );
        assert!(
            matches!(Store::open(base,"/site").await.unwrap(),Store::Local(p) if p==Path::new("/site"))
        );
        assert_eq!(s3_location("bucket/a/b/").unwrap(), ("bucket", "a/b/"));
        assert_eq!(s3_location("bucket").unwrap(), ("bucket", ""));
        for invalid in [
            "/prefix",
            "user@bucket/key",
            "bucket/../x",
            "bucket/a?x",
            "bucket/a//b",
        ] {
            assert!(s3_location(invalid).is_err());
        }
        for invalid in [
            "",
            "/absolute",
            "../outside",
            "a/../b",
            "https://example.org/path",
        ] {
            assert!(check_key(invalid).is_err());
        }
    }

    #[tokio::test]
    async fn interruption_removes_local_lock() -> Result<()> {
        let root = tempfile::tempdir()?;
        let store = Store::Local(root.path().to_owned());
        let (cancel, stop) = oneshot::channel();
        let work = async {
            assert!(root.path().join(WRITER).exists());
            cancel.send(()).unwrap();
            std::future::pending().await
        };
        assert!(store.locked::<()>(stop, work).await.is_err());
        assert!(!root.path().join(WRITER).exists());
        store.exclusive(async { Ok(()) }).await
    }

    #[tokio::test]
    async fn interruption_drains_started_writes_and_stops_new_ones() {
        let (cancel, stop) = oneshot::channel();
        let mut completed = false;
        let work = async {
            let permit = writing().await.unwrap();
            cancel.send(()).unwrap();
            tokio::time::sleep(Duration::from_millis(10)).await;
            completed = true;
            drop(permit);
            let _next = writing().await;
            panic!("started another write");
        };
        assert!(drain_on_stop::<()>(stop, work).await.is_err());
        assert!(completed);
    }

    #[tokio::test]
    async fn s3_writer_exclusion_survives_failure_and_cancellation() -> Result<()> {
        use axum::body::Bytes;
        use axum::http::{HeaderMap, Method, StatusCode, header};
        use axum::response::IntoResponse;
        use std::sync::{Arc, Mutex};

        // A single object on loopback. Reject writes without a matching precondition.
        let state = Arc::new(Mutex::new((0usize, Bytes::new())));
        let object = state.clone();
        let handler = move |method: Method, headers: HeaderMap, body: Bytes| async move {
            let (generation, bytes) = &mut *object.lock().unwrap();
            let etag = format!("\"{generation}\"");
            if method == Method::PUT {
                let ok = if *generation == 0 {
                    headers.get(header::IF_NONE_MATCH).is_some_and(|h| h == "*")
                } else {
                    headers
                        .get(header::IF_MATCH)
                        .is_some_and(|h| h == etag.as_str())
                };
                if !ok {
                    return StatusCode::PRECONDITION_FAILED.into_response();
                }
                *generation += 1;
                *bytes = body;
                return StatusCode::OK.into_response();
            }
            if *generation == 0 {
                return StatusCode::NOT_FOUND.into_response();
            }
            ([(header::ETAG, etag)], bytes.clone()).into_response()
        };
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
        let endpoint = format!("http://{}", listener.local_addr()?);
        let app = axum::Router::new().fallback(handler);
        let server = tokio::spawn(async move { axum::serve(listener, app).await });
        opendal::install_default();
        let store = Store::S3(Operator::new(
            S3::default()
                .bucket("test-bucket")
                .endpoint(&endpoint)
                .disable_config_load()
                .disable_ec2_metadata()
                .region("us-east-1")
                .access_key_id("fixture")
                .secret_access_key("fixture"),
        )?);
        let err = store
            .exclusive::<()>(async {
                ensure!(!store.claim(&Writer::new()).await?);
                bail!("operation failed")
            })
            .await
            .unwrap_err();
        assert_eq!(err.to_string(), "operation failed");
        assert_eq!(state.lock().unwrap().0, 2);

        let (ready, held) = tokio::sync::oneshot::channel();
        {
            let work = store.exclusive::<()>(async {
                ready.send(()).unwrap();
                std::future::pending().await
            });
            tokio::select! {
                r = work => panic!("writer finished early: {r:?}"),
                r = held => r?,
            }
        } // Drop the pending writer. Its task must still release the lock.
        tokio::time::timeout(Duration::from_secs(5), async {
            while state.lock().unwrap().0 != 4 {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await?;
        store.exclusive(async { Ok(()) }).await?;
        assert_eq!(state.lock().unwrap().0, 6);

        let mut writer = Writer::new();
        assert!(store.claim(&writer).await?);
        let status = store.unlock(None).await?;
        assert!(status.contains(&writer.owner));
        assert!(status.contains(&writer.acquired_at));
        assert!(status.contains(&writer.source));
        assert!(store.unlock(Some(uuid::Uuid::now_v7())).await.is_err());
        let id = Some(uuid::Uuid::parse_str(&writer.owner)?);
        // Even the right UUID cannot release a lock updated during observation.
        let active = store
            .observe_lock(id, async |duration| {
                assert!(duration > HEARTBEAT);
                store.heartbeat(&mut writer).await.unwrap();
            })
            .await;
        assert!(active.is_err());
        assert!(!store.claim(&Writer::new()).await?);
        let stranded = store.read(WRITER).await?.unwrap();
        store.observe_lock(id, async |_| {}).await?;
        assert!(store.unlock(None).await?.contains("is free"));
        assert!(store.claim(&Writer::new()).await?);
        assert!(
            store
                .release_observed(&writer.owner, &stranded)
                .await
                .is_err()
        );
        assert!(!store.claim(&writer).await?);
        server.abort();
        Ok(())
    }

    /// Reads one request and returns its first line.
    fn request_line(stream: &std::net::TcpStream) -> Result<String> {
        use std::io::{BufRead, BufReader};

        stream.set_read_timeout(Some(Duration::from_secs(10)))?;
        let mut request = BufReader::new(stream);
        let mut headers = String::new();
        while !headers.ends_with("\r\n\r\n") {
            ensure!(request.read_line(&mut headers)? != 0);
        }
        let length = headers.lines().find_map(|line| {
            let (name, value) = line.split_once(": ")?;
            name.eq_ignore_ascii_case("content-length")
                .then(|| value.parse().ok())?
        });
        request.read_exact(&mut vec![0; length.unwrap_or(0)])?;
        Ok(headers.lines().next().unwrap_or_default().to_owned())
    }

    #[tokio::test(flavor = "current_thread")]
    async fn broken_connections_and_busy_servers_are_tried_again() -> Result<()> {
        use std::net::TcpListener;

        let listener = TcpListener::bind("127.0.0.1:0")?;
        let endpoint = format!("http://{}", listener.local_addr()?);
        let server = std::thread::spawn(move || -> Result<Vec<String>> {
            let answers = [
                // The first request gets no answer.
                "",
                "503 Service Unavailable\r\nContent-Length: 0",
                "200 OK\r\nContent-Length: 7",
                // This write is made, but its answer is lost.
                "",
                "412 Precondition Failed\r\nContent-Length: 0",
                "200 OK\r\nETag: \"1\"\r\nContent-Length: 2",
                "200 OK\r\nETag: \"1\"\r\nContent-Length: 2\r\n\r\n{}",
            ];
            let mut lines = Vec::new();
            for answer in answers {
                let (mut stream, _) = listener.accept()?;
                lines.push(request_line(&stream)?);
                if let Some((status, rest)) = answer.split_once("\r\n") {
                    write!(stream, "HTTP/1.1 {status}\r\nConnection: close\r\n{rest}")?;
                    if !rest.contains("\r\n\r\n") {
                        write!(stream, "\r\n\r\n")?;
                    }
                }
            }
            Ok(lines)
        });
        opendal::install_default();
        let op = Operator::new(
            S3::default()
                .bucket("test-bucket")
                .endpoint(&endpoint)
                .disable_config_load()
                .disable_ec2_metadata()
                .region("us-east-1")
                .access_key_id("fixture")
                .secret_access_key("fixture"),
        )?;
        let store = Store::S3(retrying(op, RETRIES));
        assert_eq!(store.matches("file", None, 7).await?, Some(true));
        assert!(store.create("list", b"{}".to_vec()).await?);
        let lines = server.join().unwrap()?;
        let methods: Vec<_> = lines.iter().filter_map(|l| l.split(' ').next()).collect();
        assert_eq!(
            methods,
            ["HEAD", "HEAD", "HEAD", "PUT", "PUT", "HEAD", "GET"]
        );
        Ok(())
    }

    #[tokio::test(flavor = "current_thread")]
    async fn unsupported_conditions_fail_closed() -> Result<()> {
        use std::io::{BufRead, BufReader};
        use std::net::TcpListener;

        let listener = TcpListener::bind("127.0.0.1:0")?;
        let endpoint = format!("http://{}", listener.local_addr()?);
        let server = std::thread::spawn(move || -> Result<()> {
            for header in ["if-none-match: *", "if-match: \"old\""] {
                let (mut stream, _) = listener.accept()?;
                stream.set_read_timeout(Some(Duration::from_secs(10)))?;
                let mut request = BufReader::new(&stream);
                let mut headers = String::new();
                while !headers.ends_with("\r\n\r\n") {
                    ensure!(request.read_line(&mut headers)? != 0);
                }
                ensure!(headers.starts_with("PUT /test-bucket/test/"));
                ensure!(headers.to_ascii_lowercase().lines().any(|s| s == header));
                let mut body = [0; 2];
                request.read_exact(&mut body)?;
                stream.write_all(b"HTTP/1.1 501 Not Implemented\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")?;
            }
            Ok(())
        });
        opendal::install_default();
        let store = Store::S3(Operator::new(
            S3::default()
                .bucket("test-bucket")
                .root("test/")
                .endpoint(&endpoint)
                .disable_config_load()
                .disable_ec2_metadata()
                .region("us-east-1")
                .access_key_id("fixture")
                .secret_access_key("fixture"),
        )?);
        let first = store.create("list", b"{}".to_vec()).await.unwrap_err();
        let second = store
            .replace("list", b"{}".to_vec(), Some("\"old\""))
            .await
            .unwrap_err();
        server.join().unwrap()?;
        for e in [first, second] {
            ensure!(e.to_string().contains("conditional PUT"), "{e:#}");
        }
        Ok(())
    }
}
