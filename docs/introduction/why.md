---
title: Why use packages?
description: Decide what to publish together, what to reference and how to share a reproducible build.
---

A report may use sales, store locations and a public calendar. If the three inputs change independently, sending a colleague today's SQL leaves one question open. Which releases did the query read?

## Choose what changes together

Put the sales and store tables in one package if they need to agree at publication time. Include a data dictionary as a [named file](/creating/resources). A single release number selects both tables and the dictionary.

Install a calendar maintained elsewhere as a [dependency](/using/install). This records a reference. Readers still need permission to read that calendar. If your package contains only a model and references to external data, it needs no local tables.

## Know which files to share

| File | Purpose |
| --- | --- |
| Working `datapackage.json` | Package name, permanent ID, descriptions and allowed dependency versions |
| `fdl-lock.json` | Exact inputs used by this build |
| Published `datapackage.json` | Index of available releases for readers |

Keep the first two files with the source data or build instructions. Use `fdl install --frozen` in a build to detect missing or changed inputs. Review the lock changes from `fdl update` before adopting a newer release. Pins identify a release but cannot recover a file that its publisher removed.

## Choose how to share

For a local experiment, publish to a folder. For a team, serve the published files over HTTP and share a URL. A [registry](/publishing/registries) also lets readers use a short name. Readers can use [SQL](/using/sql) without running a database server.

[Try the sales example](/introduction/quick-start).
