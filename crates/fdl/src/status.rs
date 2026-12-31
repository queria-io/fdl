//! `fdl status`: what is not committed, pushed or published yet.

use crate::add::file_info;
use crate::host::{self, Host};
use crate::project::{Project, SOURCE};
use crate::versions::Listed;
use anyhow::Result;

/// The lines to print. The state on a host that does not answer is left out
/// with a warning, so that the changes here can be seen offline.
pub async fn status(project: &Project, to: Option<&str>) -> Result<Vec<String>> {
    let configured = to.is_some() || project.source()?.contains_key("fdl:publish");
    let host = match configured {
        // Offline, retries would only delay the warning.
        true => match host::host_with(project, to, 0).await {
            Err(e) if to.is_none() => {
                eprintln!("warning: {e:#}");
                None
            }
            host => Some(host?),
        },
        false => None,
    };
    let head = project.head()?;
    let versions = match &host {
        Some(host) => versions(host).await.unwrap_or_else(|e| {
            eprintln!("warning: cannot read host {}: {e:#}", host.name);
            None
        }),
        None => None,
    };
    let mut lines = vec![match &head {
        Some(id) => {
            let manifest = project.commit_manifest(id)?;
            let message = manifest.get("fdl:message").and_then(|m| m.as_str());
            let message = message.and_then(|m| m.lines().next()).unwrap_or_default();
            format!("commit {id}  {message}").trim_end().to_owned()
        }
        None => "no commit here yet".into(),
    }];
    lines.extend(match (&host, &versions, &head) {
        (None, ..) if !configured => Some("no host: add one with `fdl host add <FOLDER>`".into()),
        (Some(host), Some(versions), head) => Some(on_host(host, versions, head.as_deref()).await?),
        _ => None,
    });
    // A fresh checkout goes on from the latest version.
    let latest = match (&head, &host, &versions) {
        (None, Some(host), Some(versions)) if !versions.is_empty() => {
            crate::versions::latest(host).await?
        }
        _ => None,
    };
    let since = latest.is_some();
    let changes = crate::commit::uncommitted(project, latest, None, &file_info).await;
    let changes = match changes {
        Ok(changes) => changes,
        Err(e) => {
            lines.push(format!("cannot commit yet: {e:#}"));
            return Ok(lines);
        }
    };
    lines.push(match (changes.is_empty(), since) {
        (true, _) => "nothing to commit".into(),
        (_, true) => "changes since the latest version, not committed:".into(),
        _ => "changes not committed:".into(),
    });
    lines.extend(changes.iter().map(|change| format!("  {change}")));
    Ok(lines)
}

/// None if the host cannot be read, and no versions before the first publication.
async fn versions(host: &Host) -> Result<Option<Vec<Listed>>> {
    let list = host.store.read(SOURCE).await?;
    let list = list.map(|list| Listed::read(&serde_json::from_slice(&list.bytes)?));
    Ok(Some(list.transpose()?.unwrap_or_default()))
}

async fn on_host(host: &Host, versions: &[Listed], head: Option<&str>) -> Result<String> {
    let name = &host.name;
    let latest = Listed::latest(versions).ok();
    let number = latest.map(|v| format!("the latest version is {}", v.number));
    let number = number.unwrap_or_else(|| "no version yet".into());
    let Some(id) = head else {
        return Ok(format!("host {name}: {number}"));
    };
    let published = versions.iter().find(|version| version.commit == id);
    Ok(match published {
        Some(version) if latest.is_some_and(|v| v.commit == id) => {
            format!("host {name}: published as {}, the latest", version.number)
        }
        Some(version) => format!("host {name}: published as {}, {number}", version.number),
        None if host::is_pushed(host, id).await? => {
            format!("host {name}: pushed, not published, {number}")
        }
        None => format!("host {name}: not published, {number}"),
    })
}
