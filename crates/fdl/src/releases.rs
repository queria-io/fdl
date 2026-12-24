//! `releases/`: what was published under each number, in files that never change.
//!
//! The version list is what everyone reads, and the only thing that decides
//! which versions exist. The records are written after it, so that
//! `fdl repair` can make the list again if it is lost or damaged.

use crate::expire::{EXPIRED, EXPIRING, expire};
use crate::package::SOURCE;
use crate::publish::{Listed, read_list, retry_conflicts, sync_latest, write_list};
use crate::push::Host;
use crate::store::Store;
use crate::withdraw::{WITHDRAWN, manifest};
use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use semver::Version;
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashSet};

const DIR: &str = "releases/";
/// What happened to a version later goes to a file of its own.
const MARKS: [(&str, &str); 2] = [(WITHDRAWN, ".withdrawn"), (EXPIRED, ".expired")];

/// The record of a publication.
pub fn key(number: &Version) -> String {
    format!("{DIR}{number}.json")
}

/// Record what the version list says and no record does yet, which includes
/// what an interrupted run left out.
pub async fn record(host: &Host) -> Result<()> {
    let (_, list) = read_list(host).await?;
    write(&host.store, &list)
        .await
        .context("version list updated but not recorded; run the command again")
}

async fn write(store: &Store, list: &Value) -> Result<()> {
    let there: HashSet<String> = store.list(DIR).await?.into_iter().collect();
    for version in Listed::read(list)? {
        let mut entry = list["resources"][version.position].clone();
        let mut records = Vec::new();
        if let Some(entry) = entry.as_object_mut() {
            entry.shift_remove(EXPIRING);
            for (mark, suffix) in MARKS {
                if let Some(value) = entry.shift_remove(mark) {
                    records.push((suffix, json!({ mark: value })));
                }
            }
        }
        // A mark means nothing without the publication.
        records.insert(0, ("", entry));
        for (suffix, record) in records {
            let name = format!("{}{suffix}.json", version.number);
            if !there.contains(&name) {
                // False means that another run recorded the same.
                store
                    .create(&format!("{DIR}{name}"), serde_json::to_vec(&record)?)
                    .await?;
            }
        }
    }
    Ok(())
}

/// Make the version list again from the records. None if nothing was wrong,
/// or how many versions the new list has.
pub async fn repair(host: &Host) -> Result<Option<usize>> {
    let guard = host.store.lock().await?;
    let store = &host.store;
    let list = retry_conflicts(|| async move {
        let current = store.read(SOURCE).await?;
        let old = current
            .as_ref()
            .and_then(|old| serde_json::from_slice::<Value>(&old.bytes).ok())
            .filter(|list| Listed::read(list).is_ok());
        if let Some(old) = &old {
            write(store, old).await?;
        }
        let list = rebuild(host, old.as_ref()).await?;
        if old.as_ref() == Some(&list) {
            return Ok(Some(None));
        }
        let written = write_list(store, current, &list).await?;
        Ok(written.then_some(Some(list)))
    })
    .await?;
    drop(guard);
    let Some(list) = list else {
        return Ok(None);
    };
    let versions = Listed::read(&list)?;
    if versions.iter().any(|v| v.expiring) {
        expire(host, &[], true, true).await?;
    }
    sync_latest(host).await?;
    Ok(Some(versions.len()))
}

async fn rebuild(host: &Host, old: Option<&Value>) -> Result<Value> {
    let store = &host.store;
    let names = store.list(DIR).await?;
    let records = names.iter().filter_map(|name| {
        let name = name.strip_suffix(".json")?;
        let mark = MARKS.iter().find(|(_, suffix)| name.ends_with(suffix));
        let number = mark.map_or(name, |(_, suffix)| name.trim_end_matches(suffix));
        Some((Version::parse(number).ok()?, mark.map(|(mark, _)| *mark)))
    });
    let read = records.map(async |(number, mark)| {
        let suffix = MARKS.iter().find(|(m, _)| Some(*m) == mark);
        let key = format!("{DIR}{number}{}.json", suffix.map_or("", |(_, s)| s));
        let record = store.read(&key).await?;
        let record = record.with_context(|| format!("missing {key}"))?;
        let record: Value =
            serde_json::from_slice(&record.bytes).with_context(|| format!("invalid {key}"))?;
        anyhow::Ok((number, mark, record))
    });
    let read: Vec<_> = futures::stream::iter(read)
        .buffered(16)
        .try_collect()
        .await?;
    let (marks, published): (Vec<_>, Vec<_>) =
        read.into_iter().partition(|(_, mark, _)| mark.is_some());
    let mut entries: BTreeMap<Version, Value> = published
        .into_iter()
        .map(|(n, _, entry)| (n, entry))
        .collect();
    if entries.is_empty() {
        bail!(
            "host {} has no records in {DIR} to make the version list from",
            host.name
        );
    }
    for (number, mark, record) in marks {
        let mark = mark.unwrap_or_default();
        let entry = entries.get_mut(&number).and_then(Value::as_object_mut);
        let entry = entry.with_context(|| format!("missing {}", key(&number)))?;
        entry.insert(mark.into(), record[mark].clone());
        // Neither is true once the files are gone.
        entry.shift_remove("fdl:catalog");
        if mark == WITHDRAWN {
            entry.shift_remove("hash");
        }
    }
    for entry in entries.values_mut() {
        let listed = || old?["resources"].as_array()?.iter().find(|e| *e == entry);
        // Nothing records that the files are gone, so delete them again.
        if entry.get(EXPIRED).is_some() && entry.get(WITHDRAWN).is_none() && listed().is_none() {
            entry[EXPIRING] = json!(true);
        }
    }
    let mut list = match old {
        Some(old) => old.clone(),
        None => {
            let latest = entries.values().next_back().context("no version")?;
            let id = latest["fdl:commit"].as_str().context("invalid record")?;
            let name = manifest(store, id).await?.get("name").cloned();
            json!({"name": name.unwrap_or(json!("dataset")), "profile": "data-package-catalog"})
        }
    };
    list["resources"] = entries.into_values().collect();
    Listed::read(&list)?;
    Ok(list)
}
