---
title: DCAT 3 カタログ
---

FDL は [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) の語彙を使い、掲載する全リリースを一つの `catalog.jsonld` に記録します。以下は FDL が生成する JSON-LD の規則です。一般の DCAT カタログには適用しません。

## 最小例

```json
{
  "@context": {
    "dcat": "http://www.w3.org/ns/dcat#",
    "dct": "http://purl.org/dc/terms/"
  },
  "@id": "#catalog",
  "@type": "dcat:Catalog",
  "dcat:dataset": [{
    "@id": "#population",
    "@type": "dcat:Dataset",
    "dct:identifier": "population",
    "dct:title": "Population",
    "dcat:hasVersion": [{
      "@id": "#population/1.1.0",
      "@type": "dcat:Dataset",
      "dcat:version": "1.1.0",
      "dcat:distribution": [{
        "@type": "dcat:Distribution",
        "dct:conformsTo": {"@id": "https://fdl.queria.io/spec/"},
        "dcat:accessURL": {
          "@id": "https://data.example.org/population/1.1.0/datapackage.json"
        }
      }]
    }]
  }]
}
```

## データセットとバージョン

- `dcat:Catalog` の `dcat:dataset` に、データセットごとに一つの `dcat:Dataset` を置きます。`dct:identifier` は配布用の `name` と一致させます。名前はカタログ内で一意です。
- `@id` はカタログの公開 URL を基準に解決します。データセットと各リリースには別々の固定 URI を割り当てます。説明を変更しても URI は変えません。
- `dcat:hasVersion` で各リリースを参照します。`dcat:version` は配布用の `version` と同じ文字列です。`dcat:hasCurrentVersion` は任意で、掲載中のリリースを一つだけ指します。レジストリの既定値は変更しません。

## 配布先の識別

各リリースに [FDL の配布仕様](/ja/spec/)を `dct:conformsTo` で示す `dcat:Distribution` を一つ含めます。`dcat:accessURL` はそのリリースの `datapackage.json` を指す固定の HTTPS URL です。別形式の配布先を併記しても、FDL はこの URL を使います。

受信側は JSON を解析する前のファイル全体から SHA-256 を計算し、[登録時のハッシュ](/ja/spec/registry)に使います。`resources[].hash` は各テーブルの参照先に対する値です。

タイトルや説明は `title`、`description` から `dct:title`、`dct:description` に転記できます。カタログの説明を編集しても、配布済みのファイルは変更しません。
