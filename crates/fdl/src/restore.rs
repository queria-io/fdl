//! Create a local commit from a published version.

use crate::commit::{self, Authorship};
use crate::host::Host;
use crate::manifest::{BASE, CIRCUMSTANCES, KEPT, RESTORED, dataset_id};
use crate::parts::with_descriptions;
use crate::project::Project;
use crate::versions::{Listed, version_list};
use anyhow::{Context, Result, bail, ensure};
use serde_json::json;

/// Returns the new commit ID. With `data_only`, the descriptions stay those of
/// the latest version.
pub async fn restore(
    project: &Project,
    host: &Host,
    name: &str,
    data_only: bool,
    authorship: Authorship,
) -> Result<String> {
    if authorship.message.is_none() {
        bail!("say why the version is restored");
    }
    let versions = version_list(host).await?;
    let latest = Listed::latest(&versions)?;
    let version = Listed::find(&versions, name)?;
    version.has_data()?;
    if version.commit == latest.commit {
        bail!("{} is already the latest version", version.number);
    }
    let mut manifest = version.manifest(host).await?;
    // Validate all references before recording the restored snapshot.
    crate::manifest::all_files(&manifest)?;
    let now = latest.manifest(host).await?;
    if dataset_id(&manifest) != dataset_id(&now) {
        bail!("version {} has another dataset id", version.number);
    }
    let kept = manifest.get(KEPT).cloned();
    if data_only {
        manifest.descriptor = with_descriptions(manifest.descriptor, &now)?;
    }
    for key in CIRCUMSTANCES {
        manifest.shift_remove(key);
    }
    manifest.insert(RESTORED.into(), json!(version.commit));
    manifest.extend(kept.map(|kept| (KEPT.to_owned(), kept)));
    if data_only {
        manifest.insert(BASE.into(), json!(latest.commit));
    }
    // UUIDv7 sorts by time. The new commit must come after both.
    let parent = project.head()?.max(Some(latest.commit.clone()));
    commit::record(
        project,
        manifest,
        parent,
        authorship,
        crate::local::Inputs::Project(Some(host)),
    )
    .await
}

/// Upgrade the descriptor of the latest release while preserving its content.
/// Check the original schema before normalization hides the legacy spelling.
pub async fn repackage(
    project: &Project,
    host: &Host,
    message: &[String],
) -> Result<Option<String>> {
    use crate::manifest::{self, MANIFEST_SCHEMA};
    let source = project.source()?;
    let id = dataset_id(&source)
        .or_else(|| source.get("fdl:id")?.as_str())
        .context("datapackage.json has no dataset id")?;
    let list = crate::versions::read_list(host).await?.1;
    if let Some(list_id) = list.get("id") {
        ensure!(list_id == id, "the version list has another dataset id");
    }
    let versions = Listed::read(&list)?;
    let latest = Listed::latest(&versions)?;
    manifest::commit_ms(&latest.commit)?;
    let target = manifest::manifest_name(&latest.commit);
    ensure!(
        latest.path == target || latest.path == manifest::legacy_manifest_name(&latest.commit),
        "unsupported manifest path {}",
        latest.path
    );
    let raw = host
        .store
        .read(&latest.path)
        .await?
        .with_context(|| format!("missing published manifest {}", latest.path))?;
    let descriptor = latest.verified(&raw.bytes)?;
    ensure!(
        dataset_id(&descriptor) == Some(id),
        "the latest version has another dataset id"
    );
    if latest.path == target
        && serde_json::from_slice::<serde_json::Value>(&raw.bytes)?["$schema"] == MANIFEST_SCHEMA
    {
        return Ok(None);
    }

    let mut author = crate::authorship::read(project, message)?;
    ensure!(
        author.message.is_some(),
        "say why the version is repackaged"
    );
    author.git_head = None;
    let mut snapshot = crate::local::remote(host, descriptor).await?;
    manifest::all_files(&snapshot)?;
    for key in CIRCUMSTANCES {
        if key != KEPT {
            snapshot.shift_remove(key);
        }
    }
    snapshot.insert(BASE.into(), json!(latest.commit));
    let parent = project.head()?.max(Some(latest.commit.clone()));
    commit::record(
        project,
        snapshot,
        parent,
        author,
        crate::local::Inputs::Published(host),
    )
    .await
    .map(Some)
}
