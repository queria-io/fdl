---
title: メタデータと出力
description: JSON Schema の URL 体系、ソース記述から Data Package 2.0 への正規化規則、単体メタデータ出力（fdl export）の仕様。
---

FDL 0.51 はデータセットのメタデータをパッケージ管理フローに統合し、手元の記述ファイルを標準の Data Package 2.0 JSON に正規化します。

## JSON Schema

FDL 0.51 の 6 種類の JSON Schema（Draft 2020-12）は、すべて `https://fdl.queria.io/schemas/v2/` の下で公開します。

| ファイル | `$schema` URL | 未知プロパティの扱い |
| --- | --- | --- |
| 公開バージョン一覧（`datapackage.json`） | `https://fdl.queria.io/schemas/v2/catalog.json` | 許容（`true`） |
| 公開コミット目録（`datapackage-<commit>.json`） | `https://fdl.queria.io/schemas/v2/manifest.json` | 許容（`true`） |
| ソース `datapackage.json` | `https://fdl.queria.io/schemas/v2/dataset.json` | 拒否（`false`）。ただし他名前空間 `ns:key`（`ns != fdl`）と `annotations` は許容 |
| ソース スキーマ記述（`*.fdl.yml` / `*.fdl.md`） | `https://fdl.queria.io/schemas/v2/schema.json` | 拒否（`false`）。ただし他名前空間 `ns:key`（`ns != fdl`）と `annotations` は許容 |
| ソース テーブル記述（`*.fdl.yml` / `*.fdl.md`） | `https://fdl.queria.io/schemas/v2/table.json` | 拒否（`false`）。ただし他名前空間 `ns:key`（`ns != fdl`）と `annotations` は許容 |
| ロックファイル（`fdl-lock.json`） | `https://fdl.queria.io/schemas/v2/lock.json` | 許容（`true`） |

- ソース `datapackage.json` では、Data Package 2.0 公式の `$schema` URL（`https://datapackage.org/profiles/2.0/datapackage.json`）も受理します。
- ソースファイル内の未知の `fdl:*` キーは常にエラーとし、`fdl check` でタイプミスを検知します。
- スキーマ v2 での後方互換な項目追加は `/schemas/v2/` をそのまま更新し、破壊的変更のときだけ新しいメジャーパスを作ります。

## ソースから目録への正規化

書き手は省略記法や多言語マップを使ってソースファイル（`datapackage.json`、`*.fdl.yml`、`*.fdl.md`、任意の dbt `manifest.json`）を簡潔に記述できます。`fdl commit` と `fdl export` は、これらを厳密な Data Package 2.0 JSON に正規化します。

| 対象 | ソース記述の形式 | 正規化後の目録形式 |
| --- | --- | --- |
| データセット ID | `id`（UUID。既存の `fdl:id` も受理。両方同時記載はエラー） | `id` |
| 言語 | `language: "en"` + 多言語マップ `{ "en": "…", "ja": "…" }` | `languages: ["en", "ja"]`（[Language Support レシピ](https://datapackage.org/recipes/language-support/)）。先頭 `languages[0]` が既定言語 |
| 多言語テキスト | `title: { "en": "Shop", "ja": "店舗" }` | `title: "Shop"`（既定言語の文字列） + `fdl:translations: { "ja": { "title": "店舗" } }` |
| データセットのキーワード | `keywords: ["retail"]` または多言語マップ（既存の `topics` も受理。両方同時記載はエラー） | `keywords: ["retail"]` + `fdl:translations.<lang>.keywords` |
| スキーマ・表・列のキーワード | `keywords: [...]`（既存の `topics` も受理。両方同時記載はエラー） | `fdl:keywords: [...]` + `fdl:translations.<lang>.keywords` |
| ライセンス | `["CC-BY-4.0"]` または `{ id, url, title, commercial_use, share_alike, attribution_required }` | `licenses: [{ name, path, title, fdl:commercialUse, fdl:shareAlike, fdl:attributionRequired }]` |
| 出典 | `[{ id, title, url }]` または `["id"]` | `sources: [{ fdl:id, title, path }]` |
| 作成者・貢献者 | `[{ id, title, url, roles }]` | `contributors: [{ fdl:id, title, path, roles }]` |
| テーブル名 | ソースファイル（`table.json`）では常に `<schema>.<table>`（例：`main.sales`）。`main.` を省略できるのは CLI の引数だけ | 常に `<schema>.<table>`（例：`main.sales`） |
| キー | `primary_key`、`unique_keys`、`foreign_keys` | `schema.primaryKey`、`schema.uniqueKeys`、`schema.foreignKeys` |
| 列の役割 | `role`。旧形式の `dimension: categorical`・`time` も使えます | `fdl:role`（`entity`・`time`・`category`・`measure`）。`fdl:dimension` は出力しません |
| その他のメタデータ | `synonyms`、`repository`、`update_frequency`、`temporal_coverage`、`spatial_coverage`、`entities`、`hidden`、`relations`、`metrics`、`entity`、`form`、`granularity`、`unit`、`aggregate`、`asset`、`annotations` | `fdl:synonyms`、`fdl:repository`、`fdl:updateFrequency`、`fdl:temporalCoverage`、`fdl:spatialCoverage`、`fdl:entities`、`fdl:hidden`、`fdl:relations`、`fdl:metrics`、`fdl:entity`、`fdl:form`、`fdl:granularity`、`fdl:unit`、`fdl:aggregate`、`fdl:asset`、`fdl:annotations` |

## 単体メタデータ出力（`fdl export`）

FDL コアの正規メタデータ出力は、Data Package 2.0 JSON の 1 種類に絞ります。静的カタログサイト（HTML）、Markdown ドキュメント、Schema.org JSON-LD、DCAT などの生成はコアから分離し、この正規化 JSON（およびアセット）を入力とする別ツールが担います。

```sh
fdl export                         # ローカルのプロジェクトを検証し、正規化 JSON を標準出力へ出力
fdl export -o metadata.json        # 正規化 JSON をファイルへ出力
fdl export --meta-only             # データファイル無しで記述ファイル（+あれば dbt）だけを検証・出力
fdl export --out-dir dist-meta     # 公開先と同じ構造のバンドルをディレクトリへ出力
fdl export --from <URL> [VERSION]  # 公開済みコミット目録を取得・ハッシュ検証して出力
fdl export --to <HOST> [VERSION]   # fdl:publish に登録した公開先から取得して出力
```

### 出力モードと保証

- **単一 JSON 出力（標準出力または `-o`）**：正規化 Data Package 2.0 JSON を出力します。未コミットのローカルプロジェクトでは `fdl:commit` と `created` を省略し、文書 resource の `path` にはワークスペース内の相対パスが入ります。
- **`--meta-only`**：データファイルや DuckLake カタログが手元にない段階でも、メタデータの記述・検証・出力を単体で行えます。書式・重複・文書リンク・テーブル間参照を通常どおり検証し、物理 Parquet の型照合と実データに対するキー検査だけをスキップします。
- **バンドル出力（`--out-dir <DIR>`）**：`datapackage.json`（正規化目録）と `assets/<SHA-256>`（YAML front matter を除いたガイド本文・翻訳・リンク画像・添付文書）を、**公開先とまったく同じディレクトリ構造**で書き出します。これにより、外部の静的サイト生成器やドキュメント生成器は、ローカルのプレビューでも公開済みデータセットでも同じ読み込みコードで動かせます。
