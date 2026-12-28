mod add;
mod assets;
mod authorship;
mod checksum;
mod commit;
mod credentials;
mod descriptions;
mod diff;
mod disk;
mod documents;
mod ducklake;
mod expire;
mod fetch;
mod geometry;
mod host;
mod keys;
mod manifest;
mod mirror;
mod page;
mod parts;
mod profile;
mod project;
mod publish;
mod push;
mod read;
mod releases;
mod rest;
mod restore;
mod serve;
mod sql;
mod status;
mod store;
mod table;
mod upstream;
mod versions;
mod withdraw;

use anyhow::{Context, Result};
use clap::{Parser, Subcommand};
use project::Project;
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
        /// Table name, as TABLE or SCHEMA.TABLE. Defaults to the file name, in the schema `main`.
        #[arg(long)]
        name: Option<String>,
        /// Type of a column, such as code=string. Repeat for further columns. The others are found from the values.
        #[arg(long = "type", value_name = "COLUMN=TYPE", value_parser = add::typed)]
        types: Vec<add::Typed>,
        /// Encoding of a CSV or JSON file that is not UTF-8, such as shift_jis.
        #[arg(long)]
        encoding: Option<String>,
    },
    /// Remove a table that `fdl add` made. Published versions keep it.
    Remove { table: String },
    /// Add a host to publish to, or list the hosts.
    Host {
        #[command(subcommand)]
        action: HostAction,
    },
    /// Check table and column descriptions without committing.
    Check,
    /// List tables and their descriptions before committing.
    Preview,
    /// Show what is not committed, pushed or published yet.
    Status {
        /// Host name from "fdl:publish".
        #[arg(long)]
        to: Option<String>,
    },
    /// Freeze the dataset into an immutable commit.
    Commit {
        /// Why the dataset changed, if there is something to say. Repeat for further paragraphs.
        #[arg(short, long)]
        message: Vec<String>,
        /// Commit the data and keep the metadata of the latest version.
        #[arg(long, conflicts_with = "meta_only")]
        data_only: bool,
        /// Commit the metadata and keep the data of the latest version.
        #[arg(long)]
        meta_only: bool,
        /// Continue from the latest version of this host.
        #[arg(long)]
        to: Option<String>,
    },
    /// Fetch the DuckLake catalog of a version, to build on it.
    Fetch {
        #[arg(long)]
        to: Option<String>,
        /// Take the last pushed commit if it builds on the latest version.
        #[arg(long, conflicts_with = "version")]
        pushed: bool,
        /// Version number or commit ID.
        #[arg(default_value = "latest")]
        version: String,
    },
    /// Note the latest version of each upstream and definition dataset for the next commit.
    Pin,
    /// Upload a commit to a host and write its Iceberg metadata.
    Push {
        /// Host name from "fdl:publish".
        #[arg(long)]
        to: Option<String>,
        /// Commit ID. Defaults to the latest commit.
        commit: Option<String>,
    },
    /// Give a commit a version and make it the latest. Pushes it first if needed.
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
    /// Serve the local folder of a host at its URL, to read it on this computer.
    Serve {
        #[arg(long)]
        to: Option<String>,
    },
    /// List the published versions, the newest first.
    Log {
        #[arg(long)]
        to: Option<String>,
        /// Where the dataset is served from. Needs no dataset directory.
        #[arg(long, value_name = "URL", conflicts_with = "to")]
        from: Option<String>,
    },
    /// Print where to read a version: its Iceberg REST catalog, or the metadata of each table.
    Url {
        #[arg(long)]
        to: Option<String>,
        /// Where the dataset is served from. Needs no dataset directory.
        #[arg(long, value_name = "URL", conflicts_with = "to")]
        from: Option<String>,
        /// Print the SQL that reads it with DuckDB.
        #[arg(long)]
        sql: bool,
        /// Version number or commit ID.
        #[arg(default_value = "latest")]
        version: String,
    },
    /// Show what changed between two versions.
    Diff {
        #[arg(long)]
        to: Option<String>,
        /// Version number, commit ID or `latest`.
        #[arg(value_name = "OLD")]
        before: String,
        #[arg(value_name = "NEW")]
        after: String,
    },
    /// Commit the content of an earlier version again.
    Restore {
        #[arg(long)]
        to: Option<String>,
        /// Version number or commit ID.
        version: String,
        /// Why the version is restored. Repeat for further paragraphs.
        #[arg(short, long, required = true)]
        message: Vec<String>,
        /// Keep the descriptions of the latest version.
        #[arg(long)]
        data_only: bool,
    },
    /// Make the version list of a host again from the records of its versions.
    Repair {
        #[arg(long)]
        to: Option<String>,
    },
    /// Copy a published version to a store of your own. Run it again to follow the dataset.
    Mirror {
        /// Where the dataset is served from.
        url: String,
        /// A local folder or s3://<bucket>/<prefix>/.
        destination: String,
        /// Version number or commit ID.
        #[arg(default_value = "latest")]
        version: String,
        /// Files to read from the dataset a minute, to stay under its rate limit.
        #[arg(long, default_value_t = 200)]
        per_minute: u32,
    },
    /// Delete the data of old versions. Their descriptions stay.
    Expire {
        #[arg(long)]
        to: Option<String>,
        #[arg(required = true)]
        versions: Vec<semver::Version>,
        /// Delete. Without it, the command only prints what it would delete.
        #[arg(long)]
        yes: bool,
        /// Also finish what an interrupted run left.
        #[arg(long)]
        resume: bool,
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

#[derive(Subcommand)]
enum HostAction {
    /// Add a host.
    Add {
        /// Where FDL writes the files: a folder, relative to the dataset directory, or s3://<bucket>/<prefix>/.
        #[arg(default_value = "site")]
        store: String,
        /// Where readers get the files. A folder without it is for `fdl serve`, at http://localhost:8000/.
        #[arg(long)]
        url: Option<String>,
        /// A name for `--to`, if there are several hosts.
        #[arg(long, default_value = "default")]
        name: String,
    },
    /// List the hosts.
    List,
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
            project::init(&cli.dir, name.as_deref())?;
            println!("created {}", cli.dir.join(project::SOURCE).display());
        }
        Command::Add {
            file,
            name,
            types,
            encoding,
        } => {
            let project = Project::open(&cli.dir)?;
            let (name, encoding) = (name.as_deref(), encoding.as_deref());
            for line in add::add(&project, &file, name, encoding, &types)? {
                println!("{line}");
            }
        }
        Command::Remove { table } => {
            let name = add::remove(&Project::open(&cli.dir)?, &table)?;
            println!("removed table {name}");
        }
        Command::Host { action } => {
            let project = Project::open(&cli.dir)?;
            match action {
                HostAction::Add { store, url, name } => {
                    let url = host::add_host(&project, &name, url.as_deref(), &store)?;
                    println!("added host {name}: files in {store}, read at {url}");
                }
                HostAction::List => {
                    for (name, url, store) in host::hosts(&project)? {
                        println!("{name}\t{url}\t{store}");
                    }
                }
            }
        }
        Command::Check | Command::Preview => {
            let project = Project::open(&cli.dir)?;
            let checked =
                descriptions::load(&project, None, matches!(cli.command, Command::Preview))?;
            if !checked.missing.is_empty() {
                eprintln!(
                    "warning: {} data files are not here, and `fdl commit` needs them",
                    checked.missing.len()
                );
            }
            if matches!(cli.command, Command::Preview) {
                checked.preview();
            } else {
                for document in &checked.documents {
                    let path = document.path.display();
                    match &document.translation {
                        Some((of, language)) => {
                            println!("document {path} ({language} of {})", of.display())
                        }
                        None => println!("document {path}"),
                    }
                }
                println!("descriptions checked");
            }
        }
        Command::Status { to } => {
            let project = Project::open(&cli.dir)?;
            for line in status::status(&project, to.as_deref()).await? {
                println!("{line}");
            }
        }
        Command::Commit {
            message,
            data_only,
            meta_only,
            to,
        } => {
            let project = Project::open(&cli.dir)?;
            let part = match (data_only, meta_only) {
                (false, false) => None,
                (true, _) => Some(manifest::Part::Data),
                (_, true) => Some(manifest::Part::Meta),
            };
            let host = match part.is_some() || to.is_some() {
                true => Some(host::host(&project, to.as_deref()).await?),
                false => None,
            };
            let latest = match &host {
                Some(host) => versions::latest(host).await?,
                None => None,
            };
            let authorship = || authorship::read(&project, &message);
            match commit::commit(
                &project,
                part,
                latest,
                host.as_ref(),
                &add::file_info,
                &authorship,
            )
            .await?
            {
                Some(id) => println!("{id}"),
                None => println!("nothing to commit"),
            }
        }
        Command::Fetch {
            to,
            pushed,
            version,
        } => {
            let project = Project::open(&cli.dir)?;
            let host = host::host(&project, to.as_deref()).await?;
            match fetch::fetch(&project, &host, &version, pushed).await? {
                Some(version) => println!("fetched the DuckLake catalog of {version}"),
                None => println!("nothing is published: build from an empty catalog"),
            }
        }
        Command::Pin => {
            // Lines for the environment of the build, such as `$GITHUB_ENV`.
            for (name, catalog) in upstream::pin(&Project::open(&cli.dir)?).await? {
                println!("FDL_UPSTREAM_{}={catalog}", name.to_uppercase());
            }
        }
        Command::Push { to, commit } => {
            let project = Project::open(&cli.dir)?;
            let host = host::host(&project, to.as_deref()).await?;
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
            let host = host::host(&project, to.as_deref()).await?;
            let id = resolve(&project, commit)?;
            let level = if major {
                Some(diff::Level::Major)
            } else if minor {
                Some(diff::Level::Minor)
            } else {
                None
            };
            if !host::is_pushed(&host, &id).await? {
                push::push(&project, &host, &id).await?;
                println!("pushed {id} to {}", host.url);
            }
            let version = publish::publish(&project, &host, &id, level).await?;
            println!("published {id} as {version}");
        }
        Command::Serve { to } => {
            let project = Project::open(&cli.dir)?;
            let host = host::host(&project, to.as_deref()).await?;
            serve::serve(&host, || {
                println!("serving {} (stop with Ctrl-C)", host.url);
            })
            .await?;
        }
        Command::Log { to, from } => {
            let dataset = read::Dataset::open(&cli.dir, to.as_deref(), from.as_deref()).await?;
            for line in dataset.log().await? {
                println!("{line}");
            }
        }
        Command::Url {
            to,
            from,
            sql,
            version,
        } => {
            let dataset = read::Dataset::open(&cli.dir, to.as_deref(), from.as_deref()).await?;
            for line in dataset.urls(&version, sql).await? {
                println!("{line}");
            }
        }
        Command::Diff { to, before, after } => {
            let project = Project::open(&cli.dir)?;
            let host = host::host(&project, to.as_deref()).await?;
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
            let host = host::host(&project, to.as_deref()).await?;
            let mut authorship = authorship::read(&project, &message)?;
            // The content does not come from the source that is checked out.
            authorship.git_head = None;
            let id = restore::restore(&project, &host, &version, data_only, authorship).await?;
            println!("{id}");
        }
        Command::Repair { to } => {
            let host = host::host(&Project::open(&cli.dir)?, to.as_deref()).await?;
            let (versions, changed) = releases::repair(&host).await?;
            if changed {
                println!("made the list of {} versions again", versions.len());
            } else {
                println!("the version list is complete");
            }
            if let Some(version) = versions.iter().find(|v| v.expiring) {
                println!(
                    "the data of version {0} may not be deleted completely: run `fdl expire {0} --resume --yes` if no other `fdl expire` is running",
                    version.number
                );
            }
        }
        Command::Mirror {
            url,
            destination,
            version,
            per_minute,
        } => {
            let store = store::Store::open(&cli.dir, &destination).await?;
            let done = mirror::mirror(&url, store, &version, per_minute).await?;
            println!(
                "version {}: {} files copied, {} were already there, {} deleted",
                done.version, done.copied, done.kept, done.deleted
            );
        }
        Command::Expire {
            to,
            versions,
            yes,
            resume,
        } => {
            let host = host::host(&Project::open(&cli.dir)?, to.as_deref()).await?;
            let plan = expire::expire(&host, &versions, yes, resume).await?;
            for path in &plan.delete {
                println!("delete {path}");
            }
            for (version, id) in &plan.versions {
                println!("expire {version} (commit {id})");
            }
            if plan.versions.is_empty() {
                println!("nothing left to delete");
            } else {
                println!(
                    "{} files to delete, {} kept because other versions or commits read them",
                    plan.delete.len(),
                    plan.kept
                );
                if !yes {
                    println!("nothing is deleted yet: add --yes to delete");
                }
            }
        }
        Command::Withdraw {
            to,
            versions,
            message,
            yes,
        } => {
            let host = host::host(&Project::open(&cli.dir)?, to.as_deref()).await?;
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
            for version in &plan.expired {
                println!(
                    "warning: expired version {version} read a deleted file, and its manifest still holds bounds of the columns: withdraw it too"
                );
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
