---
title: FDL and other tools
description: How FDL differs from DuckLake on its own, Apache Iceberg, Delta Lake, Nessie, lakeFS and Dolt, and where each of them is the better choice.
---

FDL is not a table format. It keeps versions of a [DuckLake](https://ducklake.select/) metadata file, so it sits on top of DuckLake rather than beside Iceberg or Delta Lake. What it adds is a history that people name and review (versions, branches, tags, merges) in a plain folder or bucket, with no server.

This page says what each nearby tool is for and where it is the better choice. The statements about other tools come from their own documentation, linked at the end.

## At a glance

| | What it versions | Unit of history | Branches and merges | What it needs | Who reads it |
| --- | --- | --- | --- | --- | --- |
| FDL | A dataset: every table and view of one DuckLake metadata | A version a person commits, with author and message | Branches and tags for the whole dataset; three-way merge of rows matched by primary key | A store that can read, write and write on condition | DuckDB with DuckLake; `fdl-js` for some tables |
| DuckLake | Every table of one catalog | A snapshot on every write | None | A catalog database | DuckDB with DuckLake |
| Apache Iceberg | One table | A snapshot on every write | Branches and tags per table | An atomic swap of the table's metadata pointer, usually done by a catalog | Many engines |
| Delta Lake | One table | A commit in the table's log on every write | None in the protocol: one serial history per table | The table's log in its folder | Many engines |
| Nessie | Iceberg tables in its catalog | A commit across any number of tables | Branches, tags and commits across tables | A running Nessie server | Engines that use Nessie as their Iceberg catalog |
| lakeFS | Objects in a repository, any format | A commit of the whole repository | Branches and merges of whole files | A running lakeFS server and a key-value store | Anything that reads S3, through its gateway or API |
| Dolt | A SQL database | A commit of the whole database | Branches; three-way merge of cells matched by primary key | Dolt itself | MySQL clients |

## DuckLake on its own

DuckLake already keeps history: every write makes a snapshot, and a reader can go back to any snapshot that has not been expired, by number or by time. Its catalog lives in a database, which is also what lets many writers work at once.

FDL does not replace this. It adds what snapshots do not give: a unit people decide on ("the 2025 release"), with an author, a message, a parent and a stable ID; branches to work on before readers see a change, and merges; and a catalog frozen into a file per version, so a reader needs no database, only HTTP or S3 access. See [Versions and refs](/concepts/versions-and-refs) for how snapshots and versions relate.

Use DuckLake on its own when many writers change the data all the time and readers can reach the catalog database. Add FDL when the data is released in versions that people read and refer to.

## Apache Iceberg

Iceberg is an open table format. Each table has its own metadata and snapshots, and a commit atomically swaps the table's metadata pointer, which in practice a catalog (REST, Hive, Glue, Nessie and others) provides. Iceberg tables can have branches and tags, but they are per table: each one is a named reference to a snapshot of that table.

FDL versions all the tables and views of a dataset together, so one version is one consistent release of everything in it, and a tag names that release. It needs no catalog service: the refs in the store are the only things that move, and conditional writes keep two pushes from erasing each other.

Use Iceberg when the data has to be read and written by many engines (Spark, Trino, Flink and others), when tables are large and written often, or when an organisation already runs an Iceberg catalog. FDL is read by DuckDB, so it does not reach those engines.

## Delta Lake

Delta Lake is also a table format. Each table is a folder with a transaction log (`_delta_log`) of JSON commits and checkpoints, and the protocol gives a table "a single serial history of atomic versions". A reader can go back to an earlier version of a table.

The difference is the same as with Iceberg: Delta Lake versions each table on its own, as every write happens, and its history has no branches. FDL versions a dataset when a person commits, with branches and merges.

Use Delta Lake when the data lives in the Spark or Databricks world, or when many jobs write to the same tables.

## Nessie

Nessie is a catalog for Iceberg with Git-like branches, tags and commits, and a Nessie commit can change any number of tables. This is the closest to what FDL does for a dataset.

The difference is in what runs. Nessie is a service: "Nessie requires a server to run". FDL keeps its history as files beside the data, so a bucket or a folder is enough, and copying a dataset to another host ([mirrors](/guides/mirrors)) is copying files. Nessie works with Iceberg tables and the engines that read them; FDL works with DuckLake and DuckDB.

Use Nessie when you already use Iceberg and want branches and commits across its tables, and can run a server.

## lakeFS

lakeFS puts Git-like version control over an object store: repositories, branches, commits and merges of the objects in them, whatever their format. Clients reach it through an S3-compatible gateway or its API. It needs a running lakeFS server and a key-value store (PostgreSQL, DynamoDB or CosmosDB) for branches and uncommitted changes.

Because lakeFS does not read the files, it merges whole files: a file both branches changed is a conflict, settled by choosing one side (`source-wins` or `dest-wins`) for all of them. FDL reads the tables, so a merge matches rows by the primary key a table declares and takes each cell that only one branch changed; a conflict is a cell both changed differently. And FDL needs no server.

Use lakeFS when the files are not all DuckLake tables (images, models, Parquet written by many tools, Delta or Iceberg tables), or when many tools have to see branches through an S3 endpoint.

## Dolt

Dolt is "a SQL database you can fork, clone, branch, merge, push and pull just like a Git repository", and it speaks MySQL. Its merge works much like FDL's: rows are matched by primary key and conflicts are found cell by cell.

The difference is where the data lives. Dolt stores it in its own format and serves it as a database. FDL leaves the data as Parquet files in a bucket that DuckDB reads directly, which suits large tables read by many people over HTTP.

Use Dolt when the data is an application's database, edited row by row through SQL, and readers are MySQL clients.

## Where FDL is weaker

- Writers take turns. When two writers push to the same branch, the first wins and the second is refused and has to build again. It does not suit many writers changing the same data at once, or streaming writes. DuckLake on its own, Iceberg and Delta Lake handle those
- Readers need DuckDB. Spark, Trino and most warehouses do not read FDL. [`@queria-io/fdl-js`](/guides/reading-without-duckdb) reads tables from JavaScript, but not tables with deletes or renamed columns
- Each version keeps a full copy of the metadata file. A dataset with many versions grows by one metadata file each, until old versions are [expired](/spec/data-files#past-retention)
- A merge is only as good as the primary keys. A table without one is merged as a multiset of rows, and rows changed on both branches cannot be matched
- Access is per dataset. A host decides who reads a dataset, not a table in it (see [Public and private data](/guides/public-and-private))
- It is young. The format is still the 0.1 draft, `fdl-cli` has had breaking releases, and only DuckDB and `fdl-js` read it so far

## Sources

- DuckLake: [Time travel](https://ducklake.select/docs/stable/duckdb/usage/time_travel)
- Apache Iceberg: [Branching and tagging](https://iceberg.apache.org/docs/1.7.0/branching), [Table spec](https://iceberg.apache.org/spec/)
- Delta Lake: [Protocol](https://github.com/delta-io/delta/blob/master/PROTOCOL.md)
- Nessie: [Iceberg's Nessie page](https://iceberg.apache.org/docs/1.9.0/nessie/), [projectnessie.org](https://projectnessie.org)
- lakeFS: [Architecture](https://docs.lakefs.io/concepts/architecture/), [Internals: how merges work](https://docs.lakefs.io/concepts/internals/)
- Dolt: [Documentation](https://www.dolthub.com/docs/), [Conflicts](https://www.dolthub.com/docs/concepts/dolt/git/conflicts/)
