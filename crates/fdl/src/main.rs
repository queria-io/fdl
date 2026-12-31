mod add;
mod assets;
mod authorship;
mod bounds;
mod checksum;
mod commit;
mod credentials;
mod descriptions;
mod diff;
mod disk;
mod documents;
mod ducklake;
mod expire;
mod export;
mod fetch;
mod geometry;
mod host;
mod http_auth;
mod keys;
mod local;
mod manifest;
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

use anyhow::{Context, Result};
use clap::{Parser, Subcommand};
use project::Project;
use std::path::PathBuf;

/// Distribute datasets from static file hosts with FDL descriptors and Apache Iceberg v3 tables.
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
    /// Import or remove tables in the dataset.
    Table {
        #[command(subcommand)]
        action: TableAction,
    },
    #[command(hide = true, disable_help_flag = true)]
    Add {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        _args: Vec<String>,
    },
    #[command(hide = true, disable_help_flag = true)]
    Remove {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        _args: Vec<String>,
    },
    /// Add a host to publish to, or list the hosts.
    Host {
        #[command(subcommand)]
        action: HostAction,
    },
    /// Manage dataset dependencies and entity definitions in datapackage.json and fdl-lock.json.
    Dep {
        #[command(subcommand)]
        action: DepAction,
    },
    /// Resolve unlocked or changed dependencies into fdl-lock.json.
    Lock {
        /// Verify locked hashes and availability online.
        #[arg(long)]
        verify: bool,
    },
    /// Update dependencies in fdl-lock.json to the highest versions matching their SemVer ranges.
    Update {
        /// Dependency or definition names to update. Updates all if omitted.
        names: Vec<String>,
    },
    /// Print build environment variables from fdl-lock.json offline.
    Env,
    /// Run a command with dependency environment variables injected from fdl-lock.json offline.
    Run {
        #[arg(last = true, required = true)]
        command: Vec<String>,
    },
    /// Export normalized FDL metadata JSON (or a static bundle).
    Export {
        /// Write normalized JSON to a file instead of stdout.
        #[arg(short, long, conflicts_with = "out_dir")]
        output: Option<PathBuf>,
        /// Write a self-contained bundle (datapackage.json + assets/) matching the published layout.
        #[arg(long, value_name = "DIR")]
        out_dir: Option<PathBuf>,
        /// Validate and export from description files (+ dbt) without data files.
        #[arg(long, conflicts_with_all = ["from", "to"])]
        meta_only: bool,
        /// Host name from "fdl:publish".
        #[arg(long, conflicts_with = "from")]
        to: Option<String>,
        /// Reader URL of a published dataset. Needs no dataset directory.
        #[arg(long, value_name = "URL")]
        from: Option<String>,
        /// Version number or commit ID (when using --from or --to).
        version: Option<String>,
    },
    /// Validate descriptions and list documents, tables, guides, and keys without committing.
    Check,
    #[command(hide = true, disable_help_flag = true)]
    Preview {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        _args: Vec<String>,
    },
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
    /// Manage DuckLake catalogs for incremental builds.
    Ducklake {
        #[command(subcommand)]
        action: DucklakeAction,
    },
    #[command(hide = true, disable_help_flag = true)]
    Fetch {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        _args: Vec<String>,
    },
    /// Upload a commit to a host and write its Iceberg metadata.
    Push {
        /// Host name from "fdl:publish".
        #[arg(long)]
        to: Option<String>,
        /// Commit ID. Defaults to the latest commit.
        commit: Option<String>,
    },
    /// Commit changes if needed, push, and publish a version.
    Publish {
        #[arg(long)]
        to: Option<String>,
        /// Commit ID to publish. Cannot be combined with -m, --data-only, or --meta-only.
        #[arg(conflicts_with_all = ["message", "data_only", "meta_only"])]
        commit: Option<String>,
        /// Why the dataset changed, if there is something to say. Repeat for further paragraphs.
        #[arg(short, long)]
        message: Vec<String>,
        /// Commit the data and keep the metadata of the latest version.
        #[arg(long, conflicts_with = "meta_only")]
        data_only: bool,
        /// Commit the metadata and keep the data of the latest version.
        #[arg(long)]
        meta_only: bool,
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
        /// Where the dataset is served from. Needs no dataset directory.
        #[arg(long, value_name = "URL", conflicts_with = "to")]
        from: Option<String>,
        /// Version number, commit ID or `latest`.
        #[arg(value_name = "OLD")]
        before: String,
        #[arg(value_name = "NEW")]
        after: String,
    },
    /// Create a local commit from the latest legacy version without rebuilding its data.
    Repackage {
        /// Host whose latest version to use.
        #[arg(long)]
        to: String,
        /// Why the version is repackaged. Repeat for further paragraphs.
        #[arg(short, long, required = true)]
        message: Vec<String>,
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
    /// Inspect the S3 writer lock or release it after verifying the writer has stopped.
    Unlock {
        #[arg(long)]
        to: Option<String>,
        /// UUID of the writer you confirmed has stopped. Omit to inspect only.
        #[arg(long)]
        stopped_owner: Option<uuid::Uuid>,
    },
    /// Make the version list of a host again from the records of its versions.
    Repair {
        #[arg(long)]
        to: Option<String>,
    },
    /// Delete all host files and commit manifests of retired versions.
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
}

#[derive(Subcommand)]
enum TableAction {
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
    /// Remove a table that `fdl table add` made. Published versions keep it.
    Remove { table: String },
}

#[derive(Subcommand)]
enum DucklakeAction {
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

#[derive(Subcommand)]
enum DepAction {
    /// Add or update a dependency or definition dataset and lock it in fdl-lock.json.
    Add {
        /// Local identifier for the dependency.
        name: String,
        /// Reader URL of the upstream dataset.
        url: String,
        /// SemVer requirement (defaults to ^<latest>).
        #[arg(long)]
        version: Option<String>,
        /// Declare under fdl:definitions instead of fdl:dependencies.
        #[arg(long)]
        definitions: bool,
    },
    /// Remove a dependency or definition dataset from datapackage.json and fdl-lock.json.
    Remove {
        name: String,
        /// Remove from fdl:definitions instead of fdl:dependencies.
        #[arg(long)]
        definitions: bool,
    },
    /// List declared dependencies and their locked versions.
    List,
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    // The dispatch future includes the largest command, even for synchronous
    // commands like check. Keep it off the main thread's stack while polling.
    match Box::pin(run(Cli::parse())).await {
        Ok(0) => {}
        Ok(code) => std::process::exit(code),
        Err(e) => {
            eprintln!("error: {e:#}");
            std::process::exit(1);
        }
    }
}

async fn run(cli: Cli) -> Result<i32> {
    match cli.command {
        Command::Init { name } => {
            project::init(&cli.dir, name.as_deref())?;
            println!("created {}", cli.dir.join(project::SOURCE).display());
        }
        Command::Table { action } => {
            let project = Project::open(&cli.dir)?;
            match action {
                TableAction::Add {
                    file,
                    name,
                    types,
                    encoding,
                } => {
                    let (name, encoding) = (name.as_deref(), encoding.as_deref());
                    for line in add::add(&project, &file, name, encoding, &types)? {
                        println!("{line}");
                    }
                }
                TableAction::Remove { table } => {
                    let name = add::remove(&project, &table)?;
                    println!("removed table {name}");
                }
            }
        }
        Command::Add { .. } => {
            eprintln!("error: `fdl add` was moved to `fdl table add`");
            return Ok(2);
        }
        Command::Remove { .. } => {
            eprintln!("error: `fdl remove` was moved to `fdl table remove`");
            return Ok(2);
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
        Command::Dep { action } => {
            let project = Project::open(&cli.dir)?;
            match action {
                DepAction::Add {
                    name,
                    url,
                    version,
                    definitions,
                } => {
                    let (req, resolved) =
                        upstream::dep_add(&project, &name, &url, version.as_deref(), definitions)
                            .await?;
                    println!("added {name} ({req}, locked at {resolved})");
                }
                DepAction::Remove { name, definitions } => {
                    upstream::dep_remove(&project, &name, definitions)?;
                    println!("removed {name}");
                }
                DepAction::List => {
                    for line in upstream::dep_list(&project)? {
                        println!("{line}");
                    }
                }
            }
        }
        Command::Lock { verify } => {
            let project = Project::open(&cli.dir)?;
            let lines = upstream::lock(&project, verify).await?;
            if lines.is_empty() {
                println!(
                    "{}",
                    if verify {
                        "lockfile verified"
                    } else {
                        "lockfile is up to date"
                    }
                );
            } else {
                for line in lines {
                    println!("{line}");
                }
            }
        }
        Command::Update { names } => {
            let project = Project::open(&cli.dir)?;
            let lines = upstream::update(&project, &names).await?;
            if lines.is_empty() {
                println!("all dependencies are up to date");
            } else {
                for line in lines {
                    println!("{line}");
                }
            }
        }
        Command::Env => {
            let project = Project::open(&cli.dir)?;
            for (k, v) in upstream::env_vars(&project)? {
                println!("{k}={v}");
            }
        }
        Command::Run { command } => {
            let project = Project::open(&cli.dir)?;
            return upstream::run_command(&project, &command);
        }
        Command::Export {
            output,
            out_dir,
            meta_only,
            to,
            from,
            version,
        } => {
            let opts = export::Options {
                output: output.as_deref(),
                out_dir: out_dir.as_deref(),
                meta_only,
                to: to.as_deref(),
                from: from.as_deref(),
                version: version.as_deref(),
            };
            if let Some(json) = export::export(&cli.dir, opts).await? {
                println!("{json}");
            }
        }
        Command::Preview { .. } => {
            eprintln!("error: `fdl preview` was merged into `fdl check`");
            return Ok(2);
        }
        Command::Check => {
            let project = Project::open(&cli.dir)?;
            let checked = descriptions::load(&project, None, true)?;
            if !checked.missing.is_empty() {
                eprintln!(
                    "warning: {} data files are not here, and `fdl commit` needs them",
                    checked.missing.len()
                );
            }
            for document in &checked.documents {
                let path = document.path.display();
                match &document.translation {
                    Some((of, language)) => {
                        println!("document {path} ({language} of {})", of.display())
                    }
                    None => println!("document {path}"),
                }
            }
            checked.preview();
            println!("descriptions checked");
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
        Command::Ducklake { action } => {
            let project = Project::open(&cli.dir)?;
            match action {
                DucklakeAction::Fetch {
                    to,
                    pushed,
                    version,
                } => {
                    let host = host::host(&project, to.as_deref()).await?;
                    match fetch::fetch(&project, &host, &version, pushed).await? {
                        Some(version) => println!("fetched the DuckLake catalog of {version}"),
                        None => println!("nothing is published: build from an empty catalog"),
                    }
                }
            }
        }
        Command::Fetch { .. } => {
            eprintln!("error: `fdl fetch` was moved to `fdl ducklake fetch`");
            return Ok(2);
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
            message,
            data_only,
            meta_only,
            minor,
            major,
        } => {
            let project = Project::open(&cli.dir)?;
            let host = host::host(&project, to.as_deref()).await?;
            let level = if major {
                Some(diff::Level::Major)
            } else if minor {
                Some(diff::Level::Minor)
            } else {
                None
            };
            let has_commit_opts = !message.is_empty() || data_only || meta_only;
            // Read before committing, so that a damaged list leaves no commit.
            let listed = match releases::current(&host.store).await? {
                Some(object) => versions::Listed::read(&versions::parse_list(&object.bytes)?)?,
                None => Vec::new(),
            };
            let unpublished_head = project
                .head()?
                .filter(|head| !listed.iter().any(|v| v.commit == *head));
            let (id, created_now) = if let Some(id) = commit {
                (id, false)
            } else if has_commit_opts {
                let part = match (data_only, meta_only) {
                    (false, false) => None,
                    (true, _) => Some(manifest::Part::Data),
                    (_, true) => Some(manifest::Part::Meta),
                };
                let latest = versions::latest(&host).await?;
                let authorship = || authorship::read(&project, &message);
                match commit::commit(
                    &project,
                    part,
                    latest,
                    Some(&host),
                    &add::file_info,
                    &authorship,
                )
                .await?
                {
                    Some(id) => (id, true),
                    None => {
                        // Such as a commit of `fdl restore`, which the source does not have.
                        if let Some(head) = unpublished_head {
                            eprintln!(
                                "warning: commit {head} is not published: run `fdl publish {head}` to publish it"
                            );
                        }
                        println!("nothing to publish");
                        return Ok(0);
                    }
                }
            } else {
                if let Some(id) = unpublished_head {
                    if let Ok(changes) =
                        commit::uncommitted(&project, None, Some(&host), &add::file_info).await
                        && !changes.is_empty()
                    {
                        eprintln!(
                            "warning: uncommitted changes in the source are not included in commit {id}"
                        );
                    }
                    (id, false)
                } else {
                    let latest = versions::latest(&host).await?;
                    let authorship = || authorship::read(&project, &message);
                    match commit::commit(
                        &project,
                        None,
                        latest,
                        Some(&host),
                        &add::file_info,
                        &authorship,
                    )
                    .await?
                    {
                        Some(id) => (id, true),
                        None => {
                            println!("nothing to publish");
                            return Ok(0);
                        }
                    }
                }
            };
            let finish = async {
                if !host::is_pushed(&host, &id).await? {
                    push::push(&project, &host, &id).await?;
                    println!("pushed {id} to {}", host.url);
                }
                let version = publish::publish(&project, &host, &id, level).await?;
                println!("published {id} as {version}");
                anyhow::Ok(())
            };
            if created_now {
                finish.await.with_context(|| {
                    format!(
                        "commit {id} was kept locally; run `fdl publish` again to finish publishing"
                    )
                })?;
            } else {
                finish.await?;
            }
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
        Command::Diff {
            to,
            from,
            before,
            after,
        } => {
            let changes = if from.is_some() {
                let dataset = read::Dataset::open(&cli.dir, None, from.as_deref()).await?;
                dataset.diff(&before, &after).await?
            } else {
                // Reading two snapshots needs only .fdl, even when the working
                // descriptor is absent or under construction.
                let project = Project {
                    root: cli.dir.clone(),
                };
                if to.is_none()
                    && local::present(&project, &before)?
                    && local::present(&project, &after)?
                {
                    local::diff(&project, &before, &after)?
                } else {
                    let host = host::host(&project, to.as_deref()).await?;
                    publish::diff(&project, &host, &before, &after).await?
                }
            };
            if changes.is_empty() {
                println!("no difference");
            }
            for change in changes {
                println!("{change}");
            }
        }
        Command::Repackage { to, message } => {
            let project = Project::open(&cli.dir)?;
            let host = host::host(&project, Some(&to)).await?;
            match Box::pin(restore::repackage(&project, &host, &message)).await? {
                Some(id) => println!("{id}"),
                None => println!("nothing to repackage"),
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
        Command::Unlock { to, stopped_owner } => {
            let host = host::host(&Project::open(&cli.dir)?, to.as_deref()).await?;
            println!("{}", host.store.unlock(stopped_owner).await?);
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
            for (version, id, path) in &plan.versions {
                println!("expire {version} (commit {id}, delete {path})");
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
    }
    Ok(0)
}

fn resolve(project: &Project, commit: Option<String>) -> Result<String> {
    match commit {
        Some(c) => Ok(c),
        None => project.head()?.context("no commits yet: run `fdl commit`"),
    }
}
