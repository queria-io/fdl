//! `fdl restore`: commit the content of an earlier version again.

use crate::commit::{self, Authorship};
use crate::host::Host;
use crate::manifest::{BASE, CIRCUMSTANCES, KEPT, RESTORED, dataset_id};
use crate::parts::with_descriptions;
use crate::project::Project;
use crate::versions::{Listed, version_list};
use anyhow::{Result, bail};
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
    commit::record(project, manifest, parent, authorship, Some(host)).await
}
