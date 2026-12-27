//! JSON files and hashes on this computer.

use anyhow::{Context, Result, bail};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};

/// The path with `/` between the parts, which SQL, URLs and commits use on every
/// system. `canonicalize` puts `\\\\?\\` before the drive on Windows, and DuckDB does
/// not take `/` after it.
pub fn slashed(path: &Path) -> String {
    let path = path.display().to_string();
    if cfg!(windows) {
        let path = path.strip_prefix(r"\\?\").unwrap_or(&path);
        path.replace('\\', "/")
    } else {
        path
    }
}

/// The folder or file that a `file://` URL names. On Windows both `file://C:/data`
/// and `file:///C:/data` work.
pub fn from_file_url(url: &str) -> Option<PathBuf> {
    let path = url.strip_prefix("file://")?;
    let drive = { path.strip_prefix('/') }.filter(|p| cfg!(windows) && p.get(1..2) == Some(":"));
    Some(PathBuf::from(drive.unwrap_or(path)))
}

/// Whether the path, as a dataset gives it, stays in the folder it is joined to.
pub fn inside(path: &str) -> bool {
    !(path.starts_with('/')
        || path.contains("://")
        || path.split('/').any(|part| part == "..")
        || cfg!(windows) && path.contains(['\\', ':']))
}

pub fn sha256_file(path: &Path) -> Result<String> {
    let mut hasher = Sha256::new();
    let mut file =
        fs::File::open(path).with_context(|| format!("cannot open {}", path.display()))?;
    std::io::copy(&mut file, &mut hasher)?;
    Ok(hex::encode(hasher.finalize()))
}

pub fn read_object(path: &Path) -> Result<Map<String, Value>> {
    let text =
        fs::read_to_string(path).with_context(|| format!("cannot read {}", path.display()))?;
    match serde_json::from_str(&text)
        .with_context(|| format!("invalid JSON in {}", path.display()))?
    {
        Value::Object(m) => Ok(m),
        _ => bail!("{} must contain a JSON object", path.display()),
    }
}

/// Write JSON through a temporary file so readers never see a partial file.
pub fn write_json(path: &Path, value: &Value) -> Result<()> {
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    let tmp = path.with_extension("json.tmp");
    fs::write(&tmp, serde_json::to_string_pretty(value)? + "\n")?;
    fs::rename(&tmp, path)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paths_stay_in_their_folder() {
        assert!(inside("tables/main/t/a.parquet"));
        for path in ["/etc/passwd", "../a", "a/../../b", "s3://bucket/a"] {
            assert!(!inside(path), "{path}");
        }
        for path in [r"..\a", r"C:\a", "C:a", "C:/a"] {
            assert_eq!(inside(path), !cfg!(windows), "{path}");
        }
    }

    #[cfg(windows)]
    #[test]
    fn drives() {
        assert_eq!(slashed(Path::new(r"\\?\C:\data\a.csv")), "C:/data/a.csv");
        for url in ["file://C:/data", "file:///C:/data"] {
            assert_eq!(from_file_url(url), Some(PathBuf::from("C:/data")));
        }
    }
}
