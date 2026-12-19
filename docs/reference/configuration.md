---
title: Configuration
---

Use `fdl config` to choose the [registry](/concepts/registries) for installing and publishing datasets. Settings apply to your user account. The CLI defaults to [queria.io](/integrations/queria). Build settings belong in the project’s [datapackage.json](/reference/project).

## Check the current registry

The first command shows the default registry. The second shows which registry applies to the `finance` handle, as in `finance/sales`.

```sh
fdl config get registry
fdl config get finance:registry
```

## Selecting a registry

`fdl publish HANDLE/NAME --tag VERSION --repository DIR` commits only to the local registry. It cannot be combined with `--registry`.

For named service requests from `fdl install`, `fdl clone`, `fdl update --from` or `fdl publish`, the CLI uses the first applicable entry below.

1. The command’s `--registry URL` option
2. An exact handle match, such as `finance:registry`
3. Your `registry` setting
4. `https://queria.io`

If the request fails or the dataset is missing, the CLI never retries against another registry. A direct HTTPS URL or local path to a release’s `datapackage.json` bypasses registry selection.

## Change the registry

Replace the example URLs with your HTTPS origins. Omit credentials, paths, queries and fragments. Follow the service’s sign-in procedure and keep credentials out of the project.

### For one command

```sh
fdl install finance/sales --registry https://internal.example.org
```

This leaves your user settings unchanged.

### For a specific handle

Route the finance team’s datasets to the [internal registry](/use-cases/internal-catalog). This also changes where you publish, so check the destination with `get` before running `fdl publish`.

```sh
fdl config set finance:registry https://internal.example.org
fdl config get finance:registry
```

### Change the default

```sh
fdl config set registry https://registry.example.org
```

If you set `finance:registry` as above, `finance/sales` still uses `https://internal.example.org`.

### Remove a setting

Make `finance` use the default registry again.

```sh
fdl config unset finance:registry
```

Remove your default override with the following command. Other handle settings stay in place.

```sh
fdl config unset registry
```

## Effect on installed datasets

Changing settings leaves [datapackage.lock](/spec/lock) intact. Both `fdl update` and `fdl update sales` check the original registry for eligible updates. They skip dependencies installed with an explicit version.

To switch an installed `sales` dependency to version `1.0.1` on another registry, [specify the new source with `--from`](/guides/dependencies).

```sh
fdl update sales --from finance/sales@1.0.1 --registry https://new.example.org
```

## Operations with separate settings

- [Creating a registry](/reference/cli#fdl-init) requires an explicit origin with `fdl init NAME --registry URL`.
- With `--repository DIR`, `fdl publish` uses the registry working copy’s settings. You cannot combine it with `--registry`.
- When connecting directly with the [DuckDB extension](/integrations/duckdb), specify `REGISTRY` for services other than queria.io. The `fdl duckdb` command reads the local lockfile.
