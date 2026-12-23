//! The author, message and source commit recorded by `fdl commit`.

use crate::package::{Authorship, Project, STATE_DIR};
use anyhow::{Context, Result, bail};
use std::fs;
use std::io::IsTerminal;
use std::path::Path;
use std::process::Command;

pub fn read(project: &Project, message: &[String]) -> Result<Authorship> {
    let name = variable("FDL_AUTHOR_NAME")
        .or_else(|| git(project, &["config", "user.name"]))
        .context("no author name: set FDL_AUTHOR_NAME or Git's user.name")?;
    let text = if message.is_empty() {
        edit(project)?
    } else {
        message.join("\n\n")
    };
    let message = text.trim();
    if message.is_empty() {
        bail!("empty commit message");
    }
    Ok(Authorship {
        name,
        // Manifests are public, so Git's user.email is never copied.
        email: variable("FDL_AUTHOR_EMAIL"),
        message: message.into(),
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

/// Ask for the message in an editor. Lines starting with `#` are dropped.
fn edit(project: &Project) -> Result<String> {
    if !std::io::stdin().is_terminal() {
        bail!("no commit message: use `fdl commit -m <message>`");
    }
    let state = project.root.join(STATE_DIR);
    fs::create_dir_all(&state)?;
    let path = state.join("COMMIT_EDITMSG");
    fs::write(
        &path,
        "\n# Describe what changed. Lines starting with '#' are ignored,\n# and an empty message stops the commit.\n",
    )?;
    let editor = variable("VISUAL")
        .or_else(|| variable("EDITOR"))
        .unwrap_or_else(|| "vi".into());
    open_editor(&editor, &path)?;
    Ok(without_comments(&fs::read_to_string(&path)?))
}

fn open_editor(editor: &str, path: &Path) -> Result<()> {
    // Through the shell, since the variable may hold arguments (`code --wait`).
    // The standard output of `fdl commit` is only the commit ID, so the editor
    // draws on the standard error.
    let status = Command::new("sh")
        .args(["-c", &format!("{editor} \"$1\""), "sh"])
        .arg(path)
        .stdout(std::io::stderr())
        .status()
        .context("cannot start the editor")?;
    if !status.success() {
        bail!("the editor {editor:?} failed");
    }
    Ok(())
}

fn without_comments(text: &str) -> String {
    text.lines()
        .filter(|line| !line.starts_with('#'))
        .collect::<Vec<_>>()
        .join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn editor_writes_the_message_and_its_failure_stops() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("COMMIT EDITMSG");
        fs::write(&path, "\n# help\n").unwrap();
        // The variable may hold arguments, and the path a space.
        let script = dir.path().join("edit.sh");
        fs::write(
            &script,
            "printf '%s\\n\\n#1 stays out\\nbody # kept\\n' \"$1\" >> \"$2\"",
        )
        .unwrap();
        open_editor(&format!("sh '{}' Title", script.display()), &path).unwrap();
        let text = without_comments(&fs::read_to_string(&path).unwrap());
        assert_eq!(text.trim(), "Title\n\nbody # kept");
        assert!(open_editor("false", &path).is_err());
    }
}
