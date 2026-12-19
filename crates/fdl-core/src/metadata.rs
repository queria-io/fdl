use crate::{Resource, digest, json};
use anyhow::{Context, Result, bail, ensure};
use cap_std::fs::Dir;
use serde_json::Value;

pub fn verify(dir: &Dir, table: &Resource) -> Result<()> {
    let bytes = dir.read(&table.path)?;
    if let Some(size) = table.bytes {
        ensure!(size == bytes.len() as u64, "metadata size mismatch");
    }
    ensure!(digest(&bytes) == table.hash, "metadata hash mismatch");
    let doc = json::parse(&bytes).context("invalid Iceberg metadata JSON")?;
    let schema = current(
        &doc,
        "schemas",
        "schema-id",
        doc["current-schema-id"]
            .as_i64()
            .context("missing current-schema-id")?,
    )?;
    let fields = schema["fields"]
        .as_array()
        .context("missing Iceberg fields")?;
    ensure!(
        fields.len() == table.schema.fields.len(),
        "field count mismatch"
    );
    for (actual, expected) in fields.iter().zip(&table.schema.fields) {
        ensure!(
            actual["name"] == expected.name,
            "expected column {}",
            expected.name
        );
        let logical = match actual["type"].as_str() {
            Some("int" | "long") => "integer",
            Some("float" | "double") => "number",
            Some("string") => "string",
            Some("boolean") => "boolean",
            _ => bail!("unsupported Iceberg type for {}", expected.name),
        };
        ensure!(
            logical == expected.logical_type,
            "type mismatch for {}",
            expected.name
        );
    }
    if !doc["current-snapshot-id"].is_null() {
        let id = doc["current-snapshot-id"]
            .as_i64()
            .context("invalid current-snapshot-id")?;
        if id != -1 {
            current(&doc, "snapshots", "snapshot-id", id)?;
        }
    }
    Ok(())
}

fn current<'a>(doc: &'a Value, list: &str, key: &str, id: i64) -> Result<&'a Value> {
    let mut matches = doc[list]
        .as_array()
        .with_context(|| format!("missing {list}"))?
        .iter()
        .filter(|item| item[key].as_i64() == Some(id));
    let found = matches
        .next()
        .with_context(|| format!("missing {key} {id}"))?;
    ensure!(matches.next().is_none(), "duplicate {key} {id}");
    Ok(found)
}
