use anyhow::{Context, Result};
use fdl_core::Release;
fn main() -> Result<()> {
    let path = std::env::args_os()
        .nth(1)
        .context("usage: inspect PATH/TO/datapackage.json")?;
    let release = Release::open(path)?;
    println!("{}@{} {}", release.name, release.version, release.hash);
    for table in release.resources {
        println!("{}", table.name);
    }
    Ok(())
}
