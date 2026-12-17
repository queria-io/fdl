---
title: FDL · Frozen Data Lake
---

FDL turns tables into a package you can copy, host and query with SQL. The author chooses what to release. Each reader chooses when to update. All you need to share a package is a directory that both parties can read.

## Where to start

- [Build your first package](/getting-started) from a CSV and check the result locally.
- [Describe your tables](/guides/metadata), [read a profile](/reference/profiles) and [choose how to share the data](/reference/storage).
- [Share a release](/guides/share) with a colleague or serve it over HTTP.
- [Install a dependency](/guides/dependencies) and decide when to accept corrections.
- [Join two packages](/guides/join) using local names.

## What travels with the data

A project contains your inputs and build instructions. A build creates a package in `dist/`. Its descriptor lists the tables and files that belong together. Sharing a particular version makes it a release. Editing the project leaves existing releases intact.

Look up [commands](/reference/cli) and [datapackage.json](/reference/project). For other tools that read or write FDL packages, see the [package format](/spec/) and [lock file](/spec/lock).
