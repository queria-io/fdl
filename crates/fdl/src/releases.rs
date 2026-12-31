//! `releases/`: what was published under each number, in files that never change.
//!
//! The version list is what everyone reads, and the only thing that decides
//! which versions exist. The records are written after it, so that
//! `fdl repair` can make the list again if it is lost or damaged.

use crate::host::Host;
use crate::manifest::{CATALOG_SCHEMA, EXPIRED, EXPIRING, WITHDRAWN, dataset_id};
use crate::project::SOURCE;
use crate::store::{Object, Store};
use crate::versions::{
    Listed, next, parse_list, read_list, retry_conflicts, stored_manifest, write_list,
};
use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use semver::Version;
use serde_json::{Value, json};
use std::collections::BTreeMap;

const DIR: &str = "releases/";
/// What happened to a version later goes to a file of its own.
const MARKS: [(&str, &str); 2] = [(WITHDRAWN, ".withdrawn"), (EXPIRED, ".expired")];

/// The records of a host: the version, and what happened to it later.
pub struct Recorded(Vec<(Version, Option<&'static str>)>);

impl Recorded {
    /// Read them before the version list. A record follows its list, so the
    /// list then has at least as much, also while others publish.
    pub async fn read(store: &Store) -> Result<Self> {
        let names = store.list(DIR).await?;
        let read = |name: &String| {
            let name = name.strip_suffix(".json")?;
            let mark = MARKS.iter().find(|(_, suffix)| name.ends_with(suffix));
            let number = mark.map_or(name, |(_, suffix)| name.trim_end_matches(suffix));
            Some((Version::parse(number).ok()?, mark.map(|(mark, _)| *mark)))
        };
        Ok(Self(names.iter().filter_map(read).collect()))
    }

    /// Refuse to go on from a version list that lost something: a number could
    /// be given twice, and files that a lost version reads be deleted.
    pub fn check(&self, versions: &[Listed]) -> Result<()> {
        for (number, mark) in &self.0 {
            let listed = versions.iter().find(|v| v.number == *number);
            let complete = listed.is_some_and(|v| match *mark {
                Some(WITHDRAWN) => v.withdrawn.is_some(),
                Some(_) => v.expired.is_some(),
                None => true,
            });
            if !complete {
                bail!(
                    "the version list lost what `releases/` records about version {number}: run `fdl repair` first"
                );
            }
        }
        Ok(())
    }
}

fn key(number: &Version, mark: Option<&str>) -> String {
    let suffix = MARKS.iter().find(|(m, _)| Some(*m) == mark);
    format!("{DIR}{number}{}.json", suffix.map_or("", |(_, s)| s))
}

/// The version list, unless it lost its newest versions or what happened to
/// one. A number that comes next has a record then, or a listed one a mark.
/// Unlike the check above, this does not list files, which those who only
/// publish may not be allowed to.
pub async fn current(store: &Store) -> Result<Option<Object>> {
    retry_conflicts(|| async move {
        let current = store.read(SOURCE).await?;
        let versions = match &current {
            Some(list) => Listed::read(&parse_list(&list.bytes)?)?,
            None => Vec::new(),
        };
        let kept = { versions.iter() }.filter(|v| v.withdrawn.is_none() && v.expired.is_none());
        let marks = kept.flat_map(|v| MARKS.map(|(mark, _)| (v.number.clone(), Some(mark))));
        let lost = next(&versions).into_iter().map(|number| (number, None));
        let mut found = futures::stream::iter(lost.chain(marks))
            .map(async |(number, mark)| {
                let record = store.read(&key(&number, mark)).await?;
                anyhow::Ok(record.map(|_| number))
            })
            .buffered(16);
        while let Some(number) = found.try_next().await? {
            let Some(number) = number else { continue };
            // Another run may have changed the list in the meantime.
            let bytes = |list: &Option<Object>| list.as_ref().map(|list| list.bytes.clone());
            if bytes(&store.read(SOURCE).await?) != bytes(&current) {
                return Ok(None);
            }
            bail!(
                "the version list lost what `releases/` records about version {number}: run `fdl repair` first"
            );
        }
        Ok(Some(current))
    })
    .await
}

/// Record the newest versions of the list, back to one that has a record.
/// Does not list files either.
pub async fn append(host: &Host) -> Result<()> {
    let store = &host.store;
    let (_, list) = read_list(host).await?;
    let write = async {
        let mut entries = Vec::new();
        for version in Listed::read(&list)?.iter().rev() {
            if store.read(&key(&version.number, None)).await?.is_some() {
                break;
            }
            entries.push(&list["resources"][version.position]);
        }
        // The oldest first, so that an interrupted run leaves no gap.
        entries.reverse();
        write(
            store,
            &json!({ "resources": entries }),
            &Recorded(Vec::new()),
        )
        .await
    };
    write
        .await
        .context("version published but not recorded; run the command again")
}

/// Record what the version list says and no record does yet, which includes
/// what an interrupted run left out.
pub async fn record(host: &Host) -> Result<()> {
    let (_, list) = read_list(host).await?;
    let recorded = Recorded::read(&host.store).await?;
    write(&host.store, &list, &recorded)
        .await
        .context("version list updated but not recorded; run the command again")
}

/// Entries that are not those of a version are left out.
async fn write(store: &Store, list: &Value, recorded: &Recorded) -> Result<()> {
    for entry in list["resources"].as_array().into_iter().flatten() {
        let Ok(versions) = Listed::read(&json!({ "resources": [entry] })) else {
            continue;
        };
        let mut entry = entry.clone();
        let mut records = Vec::new();
        if let Some(entry) = entry.as_object_mut() {
            entry.shift_remove(EXPIRING);
            for (mark, _) in MARKS {
                if let Some(value) = entry.shift_remove(mark) {
                    records.push((Some(mark), json!({ mark: value })));
                }
            }
        }
        // A mark means nothing without the publication.
        records.insert(0, (None, entry));
        for version in versions {
            for (mark, record) in &records {
                if !recorded.0.contains(&(version.number.clone(), *mark)) {
                    // False means that another run recorded the same.
                    let record = serde_json::to_vec(record)?;
                    store.create(&key(&version.number, *mark), record).await?;
                }
            }
        }
    }
    Ok(())
}

/// Make the version list again from the records. Returns its versions, and
/// whether anything was wrong.
pub async fn repair(host: &Host) -> Result<(Vec<Listed>, bool)> {
    host.store
        .exclusive(async {
            let store = &host.store;
            let (list, changed) = retry_conflicts(|| async move {
                let current = store.read(SOURCE).await?;
                let old = current
                    .as_ref()
                    .and_then(|old| serde_json::from_slice::<Value>(&old.bytes).ok())
                    .filter(Value::is_object);
                if let Some(old) = &old {
                    write(store, old, &Recorded::read(store).await?).await?;
                }
                let list = rebuild(host, old.as_ref()).await?;
                if old.as_ref() == Some(&list) {
                    return Ok(Some((list, false)));
                }
                let written = write_list(store, current, &list).await?;
                Ok(written.then_some((list, true)))
            })
            .await?;
            // An earlier run may have stopped before this.
            sync_latest(host).await?;
            Ok((Listed::read(&list)?, changed))
        })
        .await
}

async fn rebuild(host: &Host, old: Option<&Value>) -> Result<Value> {
    let store = &host.store;
    let records = Recorded::read(store).await?.0;
    let read = records.into_iter().map(async |(number, mark)| {
        let key = key(&number, mark);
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
        let entry = entry.with_context(|| format!("missing {}", key(&number, None)))?;
        entry.insert(mark.into(), record[mark].clone());
        // Neither is true once the files and manifest are gone.
        entry.shift_remove("fdl:catalog");
        entry.shift_remove("hash");
    }
    for entry in entries.values_mut() {
        let listed = || old?["resources"].as_array()?.iter().find(|e| *e == entry);
        // Nothing records that the files are gone: `fdl expire --resume` has to
        // delete them again before anybody relies on them.
        if entry.get(EXPIRED).is_some() && entry.get(WITHDRAWN).is_none() && listed().is_none() {
            entry[EXPIRING] = json!(true);
        }
    }
    let mut list = match old {
        Some(old) => old.clone(),
        None => {
            let active = entries
                .values()
                .rev()
                .find(|e| e.get(EXPIRED).is_none() && e.get(WITHDRAWN).is_none())
                .or_else(|| entries.values().next_back())
                .context("no version")?;
            let id = active["fdl:commit"].as_str().context("invalid record")?;
            let manifest = stored_manifest(store, id).await?;
            let mut obj = json!({
                "$schema": CATALOG_SCHEMA,
                "profile": "data-package-catalog",
                "name": manifest.get("name").cloned().unwrap_or(json!("dataset")),
            });
            if let Some(ds_id) = dataset_id(&manifest) {
                obj["id"] = json!(ds_id);
            }
            obj
        }
    };
    list["resources"] = entries.into_values().collect();
    Listed::read(&list)?;
    Ok(list)
}

/// Send readers of the REST catalog to the latest version of the list.
pub async fn sync_latest(host: &Host) -> Result<()> {
    retry_conflicts(|| async { Ok(crate::rest::sync_latest(&host.store).await?.then_some(())) })
        .await
        .context("version list updated but catalog update failed; run the command again")?;
    Ok(())
}
