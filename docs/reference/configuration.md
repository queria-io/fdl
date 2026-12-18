---
title: Configuration
---

[datapackage.json](/reference/project) describes what to build. Registry selection is local to the CLI. It is never required for a local path or a direct descriptor URL.

These settings apply to the CLI. The [DuckDB extension](/integrations/duckdb) does not read CLI settings. Use `REGISTRY` on attachment to select a service other than queria.io.

## Selecting a registry

For a named dataset, use the first applicable setting. A registry URL is an HTTPS origin without credentials, path, query or fragment.

1. The command’s `--registry URL` option.
2. A user setting for the exact handle, such as `@example`.
3. The user’s default registry.
4. The official CLI default, [queria.io](/integrations/queria).

[Initialize a registry](/reference/cli#fdl-init) with an explicit `--registry URL`. When publishing with `--repository DIR`, use that working copy’s registry settings.

```sh
fdl config set registry https://registry.example.org
fdl config set @team:registry https://internal.example.org
fdl config get @team:registry
fdl config unset @team:registry
fdl config unset registry
```

`set` persists a user setting. `get` prints the effective origin for the given key. `unset` removes just that override. No command writes credentials into the project. Use the selected service’s authentication flow.

A failed request never falls back to a different registry. Changing settings does not rewrite a [lockfile](/spec/lock). Use an explicit update to change a dependency.
