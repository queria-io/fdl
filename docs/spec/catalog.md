---
title: DCAT 3 catalog
---

In a catalog project, `fdl build` converts the [development datapackage.json](/reference/project#catalog-definition) to `dist/catalog.jsonld`. Map the catalog’s `title` and `description` to `dct:title` and `dct:description` on `dcat:Catalog`. Group releases by the dataset `name` read from each `resources[].path`. Omit local aliases and commit IDs.

FDL writes the complete list of selected releases to `catalog.jsonld` using [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/). These rules define the JSON-LD profile for FDL exports. Other DCAT catalogs may use different conventions.

## Minimal example

```json
{
  "@context": {
    "dcat": "http://www.w3.org/ns/dcat#",
    "dct": "http://purl.org/dc/terms/"
  },
  "@id": "#catalog",
  "@type": "dcat:Catalog",
  "dct:title": "City data",
  "dcat:dataset": [{
    "@id": "#population",
    "@type": "dcat:Dataset",
    "dct:identifier": "population",
    "dct:title": "Population",
    "dcat:hasVersion": [{
      "@id": "#population/versions/1.1.0",
      "@type": "dcat:Dataset",
      "dcat:version": "1.1.0",
      "dcat:distribution": [{
        "@type": "dcat:Distribution",
        "dct:conformsTo": {"@id": "https://fdl.queria.io/spec/"},
        "dcat:accessURL": {
          "@id": "https://data.example.org/population/versions/1.1.0/datapackage.json"
        }
      }]
    }]
  }]
}
```

## Datasets and versions

- List one `dcat:Dataset` per dataset under `dcat:dataset` on the `dcat:Catalog`. Its `dct:identifier` must match the release descriptor’s `name` and be unique within this catalog.
- Resolve `@id` against the public catalog URL. Give the dataset and each release distinct, stable URIs. Keep them when descriptions change.
- Link releases with `dcat:hasVersion`. Each `dcat:version` must match the descriptor’s `version` string exactly. Optional `dcat:hasCurrentVersion` points to one listed release. It does not change the registry default.

## Identifying the distribution

Each release must have one `dcat:Distribution` whose `dct:conformsTo` identifies the [FDL release format](/spec/). Its `dcat:accessURL` is the immutable HTTPS URL of that release’s `datapackage.json`. Other formats may coexist. FDL uses this URL.

The reader computes SHA-256 over the entire descriptor before parsing JSON for the [registry digest](/spec/registry). In the dataset release descriptor, each `resources[].hash` covers a separate table reference.

Publishers can copy `title` and `description` into `dct:title` and `dct:description`. Editing a listing leaves the release files unchanged.
