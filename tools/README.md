# Convert tabledoc descriptions to FDL v2

Run this once per dataset, starting with a clean checkout or a disposable copy.
The argument is the directory containing `tabledoc.yml`. Nested datasets are
independent. Expand symlinked dbt model directories in the copy first so the
conversion cannot delete descriptions shared with other projects.

```sh
uv run tools/convert_tabledoc.py /path/to/dataset
git -C /path/to/dataset status --short
```

The script prints a source-to-destination table and removes the old descriptions
and guides after writing their replacements. It does not stage or commit files.
Running it again after conversion leaves the files unchanged.

- Dataset fields move to `datapackage.json`. Existing resources stay in
  place. Remove embedded build and listing settings first. Configure local
  destinations with `fdl host add` and external catalogs with `fdl config ducklake`.
  Conflicting description fields stop conversion. The script uses
  the HTTPS URL of the Git origin if no repository is specified. A package
  without an ID gets a new `id`. The converter preserves legacy dataset UUIDs
  under `id`. Commit this ID with the converted files.
  If the dataset already has versions of FDL v2, pass its URL with
  `--published`: FDL refuses a source whose ID differs from the published one.
- Give columns an explicit `rdfType` URI when appropriate. The script does
  not guess class URIs. Move vocabulary and analysis rules to separate resources
  or namespaced extensions and leave visibility to the consuming catalog.
  An open end of `temporal_coverage` (`end: null`) is left out.
- `v2/datapackage.json`, if any, is merged into `datapackage.json`. The
  `*.fdl.yml` files in `v2/` stay.
- Each schema in `schemas` gets a `schemas/<name>.fdl.yml` file. Table files
  stay beside their sources. A table with a Markdown guide gets a single
  `.fdl.md` file with YAML front matter. The script updates relative inline
  Markdown links to moved files. Review other references before committing.
- A root table belongs to `main`. A table one directory down takes its schema
  from that directory. For dbt models, provide a current `target/manifest.json`
  to use dbt's resolved schema and alias. Without it, the script warns and
  infers names from model paths, project settings and literal model configs.
  Check those names, especially with custom macros or dynamic configuration.
- Only the converter reads dbt metadata to resolve model names. If YAML
  descriptions are under a model path, it adds a matching `.dbtignore` rule.
  It never executes build scripts or runs dbt.

The converter reports every occurrence of `title_reading`, `issued`,
`distributions`, `sql` and `depends_on` and exits with status 1 before
writing. Review the list. To discard those fields explicitly, run

```sh
uv run tools/convert_tabledoc.py --drop-removed /path/to/dataset
```

Run `fdl -C /path/to/dataset check` with the project's actual tables
to verify the converted descriptions.

## Tests

```sh
uv run --no-project --with pyyaml python -m unittest discover -s tools
```
