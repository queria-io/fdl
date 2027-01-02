---
title: FDL
description: Install data packages, use them in SQL and publish your own versioned tables and files.
sidebar:
  label: What is FDL?
---

FDL is a data package manager. Publish tables and files together as a release. Anyone using the package can select a version and pin it in a project.

Suppose your sales report uses a public calendar. Pin its version today and you can run the report again with the same input after the calendar changes next month.

[Start with a working example](/introduction/quick-start). Install the calendar, join it to a sales CSV and publish your first release to a local folder.

## Choose a task

| Goal | Guide |
| --- | --- |
| Share a reproducible input | [Packages and versions](/introduction/why) |
| Use published data | [Install and update](/using/install) · [SQL](/using/sql) · [Python](/using/python) · [JavaScript](/using/javascript) |
| Create a package | [Import tables](/creating/import) · [Describe data](/creating/metadata) · [Include files](/creating/resources) |
| Distribute a package | [Hosting](/publishing/hosts) · [Registries](/publishing/registries) · [Private data](/publishing/authentication) |
| Keep an existing history | [Choose a migration path](/publishing/migrating-release-history) |
| Build tools | [Package specification](/spec/package) · [How reading works](/spec/architecture) · [CLI](/reference/cli) |
