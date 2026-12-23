mod add;
mod authorship;
mod descriptions;
mod diff;
mod ducklake;
mod geometry;
mod package;
mod profile;
mod publish;
mod push;
mod rest;
mod restore;
mod store;

use anyhow::{Context, Result};
use clap::{Parser, Subcommand};
use package::Project;
use std::path::PathBuf;

/// Distribute datasets from static file hosts as Apache Iceberg tables.
#[derive(Parser)]
#[command(name = "fdl", version)]
struct Cli {
    /// Dataset directory.
    #[arg(short = 'C', long, global = true, default_value = ".")]
    dir: PathBuf,
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Create datapackage.json, README.md and .gitignore.
    Init {
        /// Dataset name. Defaults to the directory name.
        #[arg(long)]
        name: Option<String>,
    },
    /// Import a CSV, JSON or Parquet file as a table.
    Add {
        file: PathBuf,
        /// Table name. Defaults to the file name.
        #[arg(long)]
        name: Option<String>,
    },
    /// Check table and column descriptions without committing.
    Check,
    /// List tables and their descriptions before committing.
    Preview,
    /// Freeze the dataset into an immutable commit.
    Commit {
        /// Why the dataset changed, if there is something to say. Repeat for further paragraphs.
        #[arg(short, long)]
        message: Vec<String>,
    },
    /// Upload a commit to a host and write its Iceberg metadata.
    Push {
        /// Host name from "fdl:publish".
        #[arg(long)]
        to: Option<String>,
        /// Commit ID. Defaults to the latest commit.
        commit: Option<String>,
    },
    /// Give a pushed commit a version and make it the latest.
    Publish {
        #[arg(long)]
        to: Option<String>,
        commit: Option<String>,
        /// Publish as at least a minor version.
        #[arg(long, conflicts_with = "major")]
        minor: bool,
        /// Publish as a major version.
        #[arg(long)]
        major: bool,
    },
    /// Show what changed between two versions.
    Diff {
        #[arg(long)]
        to: Option<String>,
        /// Version number, tag, commit ID or `latest`.
        #[arg(value_name = "OLD")]
        before: String,
        #[arg(value_name = "NEW")]
        after: String,
    },
    /// Commit the content of an earlier version again.
    Restore {
        #[arg(long)]
        to: Option<String>,
        /// Version number, tag or commit ID.
        version: String,
        /// Why the version is restored. Repeat for further paragraphs.
        #[arg(short, long, required = true)]
        message: Vec<String>,
        /// Keep the descriptions of the latest version.
        #[arg(long)]
        data_only: bool,
    },
    /// Give a published version a name that always means that version.
    Tag {
        #[arg(long)]
        to: Option<String>,
        name: String,
        /// Version number, tag, commit ID or `latest`.
        version: String,
    },
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    if let Err(e) = run(Cli::parse()).await {
        eprintln!("error: {e:#}");
        std::process::exit(1);
    }
}

async fn run(cli: Cli) -> Result<()> {
    match cli.command {
        Command::Init { name } => {
            package::init(&cli.dir, name.as_deref())?;
            println!("created {}", cli.dir.join(package::SOURCE).display());
        }
        Command::Add { file, name } => {
            let project = Project::open(&cli.dir)?;
            let name = add::add(&project, &file, name.as_deref())?;
            println!("added table {name}");
        }
        Command::Check | Command::Preview => {
            let project = Project::open(&cli.dir)?;
            let checked = descriptions::read(&project)?;
            if matches!(cli.command, Command::Preview) {
                checked.preview();
            } else {
                println!("descriptions checked");
            }
        }
        Command::Commit { message } => {
            let project = Project::open(&cli.dir)?;
            let authorship = || authorship::read(&project, &message);
            match package::commit(&project, &add::file_info, &authorship)? {
                Some(id) => println!("{id}"),
                None => println!("nothing to commit"),
            }
        }
        Command::Push { to, commit } => {
            let project = Project::open(&cli.dir)?;
            let host = push::host(&project, to.as_deref())?;
            let id = resolve(&project, commit)?;
            push::push(&project, &host, &id).await?;
            println!("pushed {id} to {}", host.url);
        }
        Command::Publish {
            to,
            commit,
            minor,
            major,
        } => {
            let project = Project::open(&cli.dir)?;
            let host = push::host(&project, to.as_deref())?;
            let id = resolve(&project, commit)?;
            let level = if major {
                Some(diff::Level::Major)
            } else if minor {
                Some(diff::Level::Minor)
            } else {
                None
            };
            let version = publish::publish(&project, &host, &id, level).await?;
            println!("published {id} as {version}");
        }
        Command::Diff { to, before, after } => {
            let project = Project::open(&cli.dir)?;
            let host = push::host(&project, to.as_deref())?;
            let changes = publish::diff(&project, &host, &before, &after).await?;
            if changes.is_empty() {
                println!("no difference");
            }
            for change in changes {
                println!("{change}");
            }
        }
        Command::Restore {
            to,
            version,
            message,
            data_only,
        } => {
            let project = Project::open(&cli.dir)?;
            let host = push::host(&project, to.as_deref())?;
            let mut authorship = authorship::read(&project, &message)?;
            // The content does not come from the source that is checked out.
            authorship.git_head = None;
            let id = restore::restore(&project, &host, &version, data_only, authorship).await?;
            println!("{id}");
        }
        Command::Tag { to, name, version } => {
            let host = push::host(&Project::open(&cli.dir)?, to.as_deref())?;
            let version = publish::tag(&host, &name, &version).await?;
            println!("tagged {version} as {name}");
        }
    }
    Ok(())
}

fn resolve(project: &Project, commit: Option<String>) -> Result<String> {
    match commit {
        Some(c) => Ok(c),
        None => project.head()?.context("no commits yet: run `fdl commit`"),
    }
}
