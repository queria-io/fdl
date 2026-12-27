//! The author, message and source commit recorded by `fdl commit`.

use crate::commit::Authorship;
use crate::project::Project;
use anyhow::{Context, Result};
use std::process::Command;

pub fn read(project: &Project, message: &[String]) -> Result<Authorship> {
    let name = variable("FDL_AUTHOR_NAME")
        .or_else(|| git(project, &["config", "user.name"]))
        .context("no author name: set FDL_AUTHOR_NAME or Git's user.name")?;
    let message = message.join("\n\n").trim().to_owned();
    Ok(Authorship {
        name,
        // Manifests are public, so Git's user.email is never copied.
        email: variable("FDL_AUTHOR_EMAIL"),
        message: (!message.is_empty()).then_some(message),
        git_head: git(project, &["rev-parse", "--verify", "HEAD"]),
    })
}

fn variable(name: &str) -> Option<String> {
    let value = std::env::var(name).ok()?.trim().to_owned();
    (!value.is_empty()).then_some(value)
}

/// The output of a Git command, or None outside a repository or without Git.
fn git(project: &Project, args: &[&str]) -> Option<String> {
    let out = Command::new("git")
        .arg("-C")
        .arg(&project.root)
        .args(args)
        .output()
        .ok()?;
    let text = String::from_utf8(out.stdout).ok()?.trim().to_owned();
    (out.status.success() && !text.is_empty()).then_some(text)
}
