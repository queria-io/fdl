---
title: 配置
description: FDL が公開先に書くファイル、Data Package 2.0 と Iceberg v3 の形式、公開先に必要な条件。
---

公開先は、オブジェクトストレージのバケットのプレフィックスかフォルダで、HTTP で配信されます。このページは、FDL で公開先のルート以下に置くファイルを定義します。

配布者は DuckLake の表を使うか、`fdl table add` で CSV、JSON、Parquet を直接取り込めます。FDL CLI は表と説明をまとめ、`fdl commit` で内容を固定し、`fdl push` で転送し、`fdl publish` で版を公開します。読み手は公開された版を変更できません。

| パス | 内容 |
| --- | --- |
| `datapackage.json` | バージョンの一覧（Data Package Catalog） |
| `datapackage-<commit>.json` | 不変なコミットの目録（Data Package 2.0） |
| `releases/<version>.json` | 公開ごとの不変な記録 |
| `releases/<version>.expired.json` | バージョンのデータを削除したときの記録 |
| `commits/<commit>.db` | DuckLake カタログのコピー（データセットにカタログがある場合） |
| `commits/HEAD` | DuckLake カタログを最後に push したコミット |
| `catalog/<commit>/<schema>.<table>/metadata/` | 1 つのテーブルの Iceberg v3 メタデータ |
| `rest/v1/config` | 最新のバージョンを指す静的 Iceberg REST カタログの入口 |
| `rest/v1/<commit>/…` | 最新のバージョンを読む人への静的 REST 応答 |
| `rest/<commit>/v1/…` | 固定した 1 つのコミットを読む人への静的 REST 応答 |
| `tables/…` | Parquet データファイル |
| `assets/<SHA-256>` | 文書、ガイド、アセット列が参照するファイル |
| `profiles/<SHA-256>.json` | 1 つのテーブルの統計要約と先頭の行 |

`<commit>` は UUIDv7 です。`1.2.0` のようなバージョン番号は、バージョンの一覧がコミットに付ける SemVer ラベルです。

FDL コアは公開先のルートに人向けの HTML ページ（ルート直下の `index.html` など）を作りません。静的なカタログサイトや人向けのドキュメントは、正規化された Data Package 2.0 の目録から別ツールで生成します。

## バージョンの一覧

公開先のルートにある `datapackage.json` は、[Data Catalog レシピ](https://datapackage.org/recipes/data-catalog/)に従う [Data Package](https://datapackage.org/) です。バージョン番号や範囲からコミットを選ぶときに使います。

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
  "profile": "data-package-catalog",
  "id": "019a3c4e-7b2a-7000-8000-000000000001",
  "name": "shop",
  "resources": [
    {
      "name": "1.0.0",
      "profile": "data-package",
      "format": "json",
      "mediatype": "application/json",
      "path": "datapackage-<commit>.json",
      "hash": "sha256:<SHA-256 of the manifest>",
      "created": "2026-12-25T01:19:50Z",
      "fdl:version": "1.0.0",
      "fdl:commit": "<commit>",
      "fdl:catalog": "catalog/<commit>/",
      "fdl:published": "2026-12-25T01:20:00Z",
      "fdl:author": { "name": "Alice" }
    }
  ]
}
```

- `$schema` と `profile: "data-package-catalog"` の両方が必須です。
- 最新のバージョンは、`resources` の中で SemVer の `fdl:version` が最も大きい項目です（`fdl:expired` や `fdl:withdrawn` が付いた項目は除きます）。
- 読む人はディレクトリを決め打ちせず、必ず各項目の `path` をたどってコミットの目録を取得する必要があります。以前のプレビュー公開先に残る `commits/<commit>.json` も、公開済みファイルを動かさずに `path` 経由で互換性を保ちます。
- 各項目は `created`・`fdl:author`・`fdl:published` を持ちます。メッセージがある場合は `fdl:message`、復元した場合は `fdl:restored` も持ちます。
- `fdl:expired` は `fdl expire` で失効・削除したバージョンに付きます。バージョンを expire すると、ホスト上から Iceberg/REST メタデータ、一覧の `path` が指すコミットの目録（`datapackage-<commit>.json` または従来の `commits/<commit>.json`）、および残るバージョンからもバージョンの無い push 済みのコミットからも参照されていないデータファイル・プロファイル・アセット・DuckLake カタログを削除し、一覧の項目から `hash` と `fdl:catalog` を除きます。`datapackage.json` には履歴の 1 行（バージョン番号・日時・作者・メッセージ・`fdl:expired`）だけを残し、バージョン番号は再利用しません。読み手は `fdl:expired` の付いた行を読めないバージョンとして扱います。
- `fdl:withdrawn` は、公開済みバージョン一覧に残る取り下げ済みエントリを読むための読み取り専用プロパティです。読み手は `fdl:withdrawn` の付いた行を読めないバージョンとして扱います（バージョン解決から除外し、データ読み取りを拒否します）。取り下げ済みの行は `hash`・`created`・`fdl:published`・`fdl:catalog` を持たないことがあります。FDL が新しく `fdl:withdrawn` を書き込むことはありません。

## キャッシュと不変性

上書き更新するパスは、次の 3 つだけです。

- `datapackage.json`（`no-cache`）
- `commits/HEAD`（`no-cache`）
- `rest/v1/config`（`max-age=60`）

それ以外のすべての公開オブジェクト（`datapackage-<commit>.json`、`releases/<version>.json`、`profiles/<SHA-256>.json`、`assets/<SHA-256>`、`tables/…`、`catalog/<commit>/…`、`rest/…/<commit>/…`）は、一度書き込んだら**不変（immutable）**であり、長期キャッシュ（例：`max-age=31536000, immutable`）できます。`fdl expire` はオブジェクトを上書きせず削除し、途中中断しても安全に再開できるよう一覧の `path` が指すコミットの目録を最後に削除します。誤って公開したデータをホストから削除したい場合は、まず問題のデータを含まない新しいバージョンを公開したうえで、対象のバージョンに `fdl expire` を実行します。データファイルやプロファイルなど共有されているファイルは、ほかにそれを参照するバージョンやバージョンの無い push 済みのコミットが残っていると削除されないため、該当するすべてのバージョンを expire する必要があります（すでに読み手や外部キャッシュへ取得済みのコピーは取り消せません）。

## 公開の記録

`releases/<version>.json` は、公開時点のバージョン一覧の項目（行データや列の境界値を含まない一覧メタデータのみ）をそのまま持ちます。記録は変更しません。`fdl expire` は `releases/<version>.expired.json` を追加します。`fdl repair` は `releases/` から `datapackage.json` を作り直します。読む人には必要ありません。

`fdl expire` は、保持するバージョンと未公開の転送済みコミットが参照するファイルを保護します。共有ファイルの整理後、カタログと目録の削除前に、コミット ID、バージョン番号、目録のハッシュを `expiration/<commit>.json` に保存します。再開時はこの記録を確認します。記録がない時点で必要な目録や Iceberg メタデータが欠けている場合は削除を中止します。

`fdl push`、`fdl publish`、`fdl repair`、`fdl expire --yes` は、配信先への書き込みが重ならないように `.fdl-publish.lock` を使います。ローカルでは一時ファイルを作ります。S3 では JSON に所有者の UUID（`owner`）、取得時刻（`acquiredAt`）、実行元（`source`）を記録し、書き込み中は約 10 秒ごとに `heartbeat` を更新します。解放時は条件付き PUT で `owner` を `null` にします。強制終了後の復旧は[公開の手順](/ja/guides/publishing)を参照してください。

## コミットの目録

`datapackage-<commit>.json` を公開先のルートに置くことで、目録内のすべての相対 `path`（`tables/…` や `assets/…`）が、Data Package 2.0 仕様に従って上位ディレクトリ参照なしで直接解決できます。

コミットの目録は `https://fdl.queria.io/schemas/v2/manifest.json` と Data Package 2.0 に準拠します。標準プロパティ（`id`・`name`・`title`・`description`・`keywords`・`languages`・`homepage`・`created`・`licenses`・`sources`・`contributors`・`resources`）にデータセットの基本メタデータを置き、FDL 独自の拡張には `fdl:` + lowerCamelCase を使います（詳しくは[メタデータと出力](/ja/spec/metadata)を参照してください）。

### テーブルの resource

- すべてのテーブルの resource は、`type: "table"`、`format: "parquet"`、`mediatype: "application/vnd.apache.parquet"`、`schema` を持ちます。`type: "table"` の無い resource はテーブルではありません。
- `name` は `fdl table add` で `main` に取り込んだテーブルも含め、**常に `<schema>.<table>`（例：`main.sales`）の完全修飾名**にします。
- `path`（相対 Parquet パスの配列）は、**標準の Data Package / Parquet リーダーが列名ベースで直接安全に読める場合だけ**出力します。
  1. 削除ファイルを持たないこと（`fdl:files` のどの項目にも `deletes` がないこと）。
  2. すべての Parquet ファイルの物理スキーマ（列名と型）が、テーブルの現在の論理スキーマと一致していること（書き換え前の列名変更・型変更・列削除後の同名再追加が残っていないこと）。
  両方を確認できないテーブルでは `path` を省略します。`path` は Data Package のツールのための項目です。テーブルを読む正式な経路は、[静的な Iceberg REST カタログ](#iceberg-メタデータと静的-rest-カタログ)です。
- `fdl:files` は、`fdl` のコマンドが使うデータファイルの記録です。この項目は任意で、今後のリリースで出力をやめることがあります。読み手はこの項目に頼らず、ファイル・列・削除した行・統計を Iceberg から取得してください。
- `fdl:files` の各項目は `path`・`bytes`・`rows` を持ち、利用可能な場合は `hash`・`lower`・`upper`・`nulls`・`deletes` も持ちます。
  - `lower` と `upper` は、DuckLake テーブルと `fdl table add` で取り込んだテーブルの両方について、ファイル単位の最小値・最大値を `fdl:id` キーの JSON 文字列として列型ごとに次の形式で記録します。

    | 列の型 | 文字列の形式 | 例 |
    | --- | --- | --- |
    | `boolean` | 小文字の `"false"` または `"true"` | `"true"` |
    | `int`、`long` | 先頭ゼロや `+` なしの 10 進符号付き整数 | `"-42"`、`"1000"` |
    | `float`、`double` | 有限な 10 進浮動小数文字列。`NaN` や非有限値を含むファイルではその列の `lower`・`upper` を省略 | `"-1.5"`、`"0.0"`、`"1e-6"` |
    | `decimal(p,s)` | 小数点以下が必ず `s` 桁の 10 進数。`s` が 0 なら `.` は付きません。DuckLake の列のうち、18 桁を超える DECIMAL か、過去にそうだった列の値は、データセットのディレクトリにある Parquet ファイルから取ります。ファイルが無ければ、同じファイルを含む以前のコミットの値を使い、それも無ければ省略します。DuckDB 1.5.0〜1.5.4 がカタログに誤った値を記録するためです | `"-0.50"` |
    | `string` | UTF-8 文字列そのまま（UTF-8 バイト順） | `"Tokyo"` |
    | `date` | ISO 8601 の日付 `YYYY-MM-DD`（4 桁ゼロ埋めの年 `0000`–`9999`） | `"2026-12-25"` |
    | `time` | タイムゾーンなしの ISO 8601 時刻 `HH:MM:SS.ffffff`（小数点以下 6 桁固定、マイクロ秒精度） | `"09:30:00.000000"` |
    | `timestamp` | タイムゾーンなしの ISO 8601 日時 `YYYY-MM-DDTHH:MM:SS.ffffff`（区切りは `T`、小数点以下 6 桁固定、マイクロ秒精度） | `"2026-12-25T09:30:00.000000"` |
    | `timestamptz` | UTC に正規化した末尾 `Z` の ISO 8601 / RFC 3339 瞬間時刻 `YYYY-MM-DDTHH:MM:SS.ffffffZ`（区切りは `T`、小数点以下 6 桁固定、マイクロ秒精度。`+09:00` や `+00:00` などのオフセットは書き込み前に `Z` へ変換） | `"2026-12-25T01:20:00.123456Z"` |

    秒・ミリ秒などマイクロ秒より粗い精度は末尾をゼロ埋めして 6 桁にします。ナノ秒などマイクロ秒より細かい精度は、プルーニングが安全になる方向へ丸めます（`lower` は切り捨て、`upper` は切り上げ）。浮動小数のゼロ境界（`0`・`0.0`・`-0.0`）を Iceberg のように符号付きゼロを区別する形式へ変換するときは、`lower` を `-0.0`、`upper` を `+0.0` に広げます。4 桁年で表せない日付など上記形式で表現できない値がある場合は、その列の境界を省略し、読み手がファイルを走査するようにします。
  - `nulls` はトップレベル列の NULL 件数を `fdl:id` キーで記録します。
- 要約がある場合は、`fdl:profile` が `profiles/<SHA-256>.json` の `path`・`bytes`・`hash` を指します。

### コミットの目録に記録するキー

テーブルの制約は Table Schema 2.0 に合わせて `schema` の下に記録します。

- `schema.primaryKey`: 列名の配列（NULL と重複を許しません）
- `schema.uniqueKeys`: 列名配列の配列（構成する列のいずれかが NULL の行は検査から除きます）
- `schema.foreignKeys`: `{ "fields": [...], "reference": { "resource"?: "<schema>.<table>", "fields": [...] } }` の配列（自己参照は `resource` を省略します。参照先の列は主キーまたは一意キーである必要があり、全列に値がある行には参照先の行が必要です）

`fdl:unchecked` には、コミット時に検証できなかった制約の種類（`primary_key`・`unique_keys`・`foreign_keys`）を記録します。空配列の場合は、宣言されたすべてのキーが検査を通過したことを意味します。

### 文書とアセットの resource

`type: "table"` を持たない resource は、`assets/<SHA-256>` の下にある文書またはアセットです。

```json
{
  "name": "README.md",
  "path": "assets/<SHA-256 of the content>",
  "bytes": 7,
  "hash": "sha256:<SHA-256 of the content>",
  "mediatype": "text/markdown",
  "fdl:about": [""],
  "fdl:role": "guide"
}
```

- `fdl:about` は、その文書が説明するスキーマとテーブル（`<schema>.<table>`）の一覧です。データセット全体は `""` で表します。
- `fdl:role` は `guide`・`image`・`asset` のいずれかです。
- ガイドの翻訳は `fdl:about` や `fdl:role` を持たず、`fdl:translationOf` に元のガイド名、`fdl:language` に BCP 47 言語タグを持ちます。元のガイドの言語は `languages[0]` です。

### コミット全体のプロパティ

| プロパティ | 内容 |
| --- | --- |
| `id` | データセットの変わらない UUID |
| `fdl:commit` | このコミットの UUIDv7 |
| `fdl:parent` | 親コミットの ID（ある場合） |
| `created`・`fdl:author`・`fdl:message` | コミットの時刻・作者・メッセージ |
| `fdl:gitHead` | チェックアウトしていた Git のコミットハッシュ（ある場合） |
| `fdl:restored` | 内容を復元した元のコミット（ある場合） |
| `fdl:base` | `--data-only` / `--meta-only` で、もう一方の部分を取った元のコミット |
| `fdl:ducklakeCatalog` | DuckLake カタログのコピー（`commits/<commit>.db`、任意） |
| `fdl:dependencies` | データの作成に使った上流データセットの固定バージョン |
| `fdl:definitions` | 列の識別子定義を参照したデータセットの固定バージョン |

## Iceberg メタデータと静的 REST カタログ

テーブルを読む正式な経路は、静的な Iceberg REST カタログの 1 つです。コミット目録は、テーブルの説明・バージョン・依存を記録します。

FDL は、すべてのテーブルについて **Apache Iceberg Format Version 3** を書き出します。

- テーブルメタデータは `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json` に置きます。
- データファイルは公開先の読み取り用 URL の下の完全な URL で指します。
- DuckLake の削除ファイルは、Puffin ファイル（`data/deletes.puffin`）内の Iceberg v3 削除ベクタに変換します。
- トップレベルのジオメトリ列は、Parquet フッターの CRS を保ったまま Iceberg v3 の `geometry` 型として公開します。
- `fdl push` は読み取り専用の静的 Iceberg REST カタログの応答を `rest/<commit>/v1/`（コミット固定）と `rest/v1/<commit>/`（最新用）の両方に書きます。`fdl publish` は `rest/v1/config` の `overrides.prefix` を最新コミット ID に更新します。
- ローカルのフォルダ（GitHub Pages に配備するフォルダを含む）では、`namespaces` をファイルとディレクトリの両方にできないため、一覧は各ディレクトリ内の `index.html`（例：`namespaces/index.html`）に書きます。HTTP サーバーはディレクトリへのリクエストに `index.html` を返す必要があります。

### カタログからテーブルを読む

Iceberg v3 に対応したクライアントは、カタログの URL とテーブル名で公開テーブルを読めます。たとえばコミットを固定して `main.sales` を読む場合、接続先は `<host>/rest/<commit>` です。この URL の下にある `v1/config` を読み、`v1/namespaces/main/tables/sales` からテーブルの情報を取得します。どちらのリクエストにも Data Package のファイルは不要です。

読み手は次の手順でコミットを固定します。

1. 公開済みのバージョン番号や範囲を指定した場合は、`datapackage.json` から有効なバージョンを選び、その `fdl:commit` をすべてのテーブルに使います。一覧の `fdl:catalog` は Iceberg メタデータのディレクトリを指します。REST の接続先は `<host>/rest/<commit>` です。
2. テーブルの応答にあるスキーマと現在のスナップショットを使います。スナップショットのマニフェスト一覧と各マニフェストからデータと削除情報の場所を取得します。Iceberg のフィールド ID で列を照合し、削除ベクタを適用してから行を返します。
3. Iceberg メタデータが欠けている場合や形式に対応していない場合はエラーを返します。resource の `path` や `fdl:files` を代わりに使ったり、別のコミットに切り替えたりしません。

ライセンス、出典、説明など、パッケージの情報が必要なときはコミットの目録を取得します。テーブルの読み取りには、この目録のファイル一覧を使いません。

## ゲートウェイでのバージョン指定

公開先の前に置くゲートウェイは、`@` で始まるパスの 1 段でバージョンを受け付けられます。静的な公開先では不要です。読み手が `datapackage.json` からバージョンを選び、コミットのパスを使います。

| データセットの URL に続くパス | 返すファイル |
| --- | --- |
| `@1.2.0/datapackage.json` | バージョンの一覧の `path` が指す目録（通常は `datapackage-<commit>.json`） |
| `@1.2.0/iceberg/…` | `rest/<commit>/…` |
| `@1.2.0/` に、目録に書かれた相対パス（`tables/…`、`assets/…`、`profiles/…`、`commits/<commit>.db` など）を続けたもの | バージョンの段を除いた同じパス |

- 段には、`@` に完全なバージョン番号を続けたもの、`@1` のようにメジャーバージョンを続けたもの（1.x の最新）、`@latest` のどれかを使います。ゲートウェイはバージョンの一覧からコミットを探し、取り下げたバージョンと期限切れのバージョンは選びません。ファイルはバージョンごとに複製しません。
- `@1` と `@latest` が指すバージョンは、公開によって変わることがあります。その下の `iceberg/v1/config` では、選んだコミットを `overrides.prefix` に入れて返し、同じ段の `iceberg/v1/<commit>/…` には `rest/v1/<commit>/…` を返します。接続中に別のバージョンが公開されても、クライアントは 1 つのバージョンを読み続けます。
- `@1` と `@latest` の下の `datapackage.json` と、コミットを含まない `iceberg/…` の応答は、公開で変わることがあるため、キャッシュを短くします（例: `max-age=60`）。
- `@` で始まる先頭の段は、バージョンの指定に予約します。公開先のルートの下に、この形の名前は置きません。
- パッケージ名では `owner/name@1.2.0` のように、名前の後ろにバージョンを付けます。同じバージョンの URL は `<データセットの URL>/@1.2.0/` です。

## データファイル

データファイルは不変で、バージョンの間で共有されます。`fdl table add` で取り込んだテーブルは `tables/` の下に置きます。DuckLake データセットでは、`fdl:ducklake.path` に指定した相対プレフィックスの下に置きます。

## 公開先に必要なこと

- **読み取り**：読み取り用 URL の下のファイルを HTTP(S) の `GET` とバイト範囲（`Range`）リクエストで配信すること。ブラウザのリーダー（Icebird や DuckDB-Wasm など）から読む場合は、`GET`・`HEAD`・`Range` を許可し、`Content-Length`・`Content-Range`・`Accept-Ranges` を公開する CORS ヘッダも必要です。
- **認証（任意）**：非公開・エンタープライズ運用では、同じ静的ファイル配置の手前に認証プロキシやゲートウェイを置けます（[認証情報](/ja/spec/credentials)を参照してください）。
- **書き込み**：読み取り・書き込み・条件付き PUT（`If-None-Match` / `If-Match`）が必要です。`fdl push` と `fdl publish` はファイルの一覧を取得しませんが、Amazon S3 は一覧の権限が無いと、存在しないファイルに 404 ではなく 403 を返します。`fdl repair` と `fdl expire` には一覧の権限、`fdl expire` には削除の権限も必要です。

## 前方互換性

公開される記述子（`datapackage.json`、`datapackage-<commit>.json`、`fdl-lock.json`）は未知のプロパティを許容します（`additionalProperties: true`）。読む側は未知のプロパティを無視する必要があります。これにより、将来の拡張（Iceberg のパーティション定義や、古いバージョン一覧のアーカイブ分割など）を、FDL のリーダーを壊さずに追加できます。
