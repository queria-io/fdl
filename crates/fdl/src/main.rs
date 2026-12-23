mod add;
mod authorship;
mod descriptions;
mod ducklake;
mod geometry;
mod package;
mod profile;
mod publish;
mod push;
mod rest;
mod store;
mod withdraw;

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
        /// What changed. Repeat for further paragraphs. Opens an editor when omitted.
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
    /// Make a published version the one readers get by default.
    Default {
        #[arg(long)]
        to: Option<String>,
        version: semver::Version,
    },
    /// Mark a published version as one not to use. Its files stay readable.
    Deprecate {
        #[arg(long)]
        to: Option<String>,
        version: semver::Version,
        /// Why the version should not be used.
        #[arg(short, long, required_unless_present = "undo")]
        message: Option<String>,
        /// Take the mark back.
        #[arg(long, conflicts_with = "message")]
        undo: bool,
    },
    /// Delete the data of versions that must not stay public.
    Withdraw {
        #[arg(long)]
        to: Option<String>,
        #[arg(required = true)]
        versions: Vec<semver::Version>,
        /// Why they are withdrawn. Readers see it, so leave the data out of it.
        #[arg(short, long, required_if_eq("yes", "true"))]
        message: Option<String>,
        /// Delete. Without it, only print what would be deleted.
        #[arg(long)]
        yes: bool,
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
                Some(publish::Level::Major)
            } else if minor {
                Some(publish::Level::Minor)
            } else {
                None
            };
            let version = publish::publish(&project, &host, &id, level).await?;
            println!("published {id} as {version}");
        }
        Command::Default { to, version } => {
            let host = push::host(&Project::open(&cli.dir)?, to.as_deref())?;
            publish::set_default(&host, &version).await?;
            println!("{version} is the default");
        }
        Command::Deprecate {
            to,
            version,
            message,
            undo,
        } => {
            let host = push::host(&Project::open(&cli.dir)?, to.as_deref())?;
            publish::deprecate(&host, &version, message.as_deref()).await?;
            println!(
                "{version} is {}",
                if undo {
                    "no longer deprecated"
                } else {
                    "deprecated"
                }
            );
        }
        Command::Withdraw {
            to,
            versions,
            message,
            yes,
        } => {
            let host = push::host(&Project::open(&cli.dir)?, to.as_deref())?;
            let reason = if yes { message.as_deref() } else { None };
            let plan = withdraw::withdraw(&host, &versions, reason).await?;
            for (version, id) in &plan.versions {
                println!("withdraw {version} (commit {id})");
            }
            for id in &plan.commits {
                println!("withdraw commit {id}, which has no version");
            }
            for path in &plan.delete {
                println!("delete   {path}");
            }
            for (path, version) in &plan.keep {
                println!("keep     {path}, which {version} reads");
            }
            if plan.python && !plan.delete.is_empty() {
                println!(
                    "warning: versions/ on this host was written by the Python CLI. Its versions are not checked, and those that read a deleted file stop working: withdraw them with that CLI"
                );
            }
            if plan.versions.is_empty() {
                println!("nothing left to delete");
            } else if !yes {
                println!("nothing is deleted yet: add --yes to delete");
            }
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
