---
title: 配置
description: FDL のバージョン一覧、固定目録、Iceberg v3 の表、書き手用の記録。
---

公開先は、オブジェクトストレージのバケットのプレフィックスかフォルダで、HTTP で配信されます。このページは、FDL で公開先のルート以下に置くファイルを定義します。

配布者は DuckLake の表を使うか、`fdl add` で CSV、JSON、Parquet を直接取り込めます。FDL CLI は表と説明をまとめ、`fdl commit` で内容を固定し、`fdl push` で転送し、`fdl publish` で版を公開します。読み手は公開された版を変更できません。

例えばレジストリの基点が `https://example.org/packages/` の場合、`city/sales` は `https://example.org/packages/city/sales/` を公開先のルートとします。保存先のバケット名やプレフィックスは任意です。静的ホストやゲートウェイはそのルート以下の相対パスを保ち、一覧の読み取りとデータの範囲取得を提供します。専用の検索 API は不要です。読み取り URL には認証情報、クエリ、フラグメント、空白、バックスラッシュ、ドットだけの相対パス、符号化したパス区切りを含めません。

| パス | 内容 |
| --- | --- |
| `datapackage.json` | FDL のバージョン一覧 |
| `datapackage-<commit>.json` | 不変な FDL のコミット目録 |
| `releases/<version>.json` | 公開ごとの不変な記録 |
| `releases/<version>.expired.json` | バージョンのデータを削除したときの記録 |
| `commits/<commit>/recovery.json` | 書き手に必須の復旧記録 |
| `commits/<commit>.db` | DuckLake カタログのコピー（データセットにカタログがある場合） |
| `commits/legacy.json` | 移行したホストだけが持つ復旧記録 |
| `commits/ID` | 予約済みの名前と ID |
| `commits/HEAD` | DuckLake カタログを最後に push したコミット |
| `catalog/<commit>/<schema>.<table>/metadata/` | 1 つのテーブルの Iceberg v3 メタデータ |
| `rest/<commit>/v1/…` | 固定した 1 つのコミットを読む人への静的 REST 応答 |
| `tables/…` | Parquet データファイル |
| `assets/<SHA-256>` | 名前付きファイル、文書、ガイド、アセット列が参照するファイル |
| `profiles/<SHA-256>.json` | 列統計とサンプル行（任意） |

`<commit>` は UUIDv7 です。`1.2.0` のようなバージョン番号は、バージョンの一覧がコミットに付ける SemVer ラベルです。

既存の URL と ID を引き継ぐ場合は、[移行コマンド](/ja/reference/cli)を使います。以下の一覧例は新規パッケージのものです。

## バージョンの一覧

バージョン一覧には [Data Catalog レシピ](https://datapackage.org/recipes/data-catalog/) のプロパティを利用します。各リソースは 1 つの FDL 目録を指します。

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
      "fdl:commit": "<commit>",
      "fdl:published": "2026-12-25T01:20:00Z"
    }
  ]
}
```

- `$schema` と `profile: "data-package-catalog"` の両方が必須です。
- ルートの `id` と `name` は目録と照合します。有効な版の `resources[].name` を SemVer として比較し、最大のものを最新版とします。
- `path` から目録を取得して `hash` と照合し、`fdl:commit` の一致を確認してからメタデータと表を組み合わせます。
- `fdl:published` は公開日時です。作者とメッセージはコミット目録に記録します。
- 失効版は番号と `fdl:expired` の UTC 日時（`YYYY-MM-DDTHH:mm:ssZ`）を残し、ハッシュを除きます。失効版を指定した要求は拒否します。

## 移行した公開履歴

例として、同じ URL に旧版 `1.0.0`、`1.1.0`、`1.2.0`、`1.2.1` があれば、4 行の内容と順序を保って新しい `2.0.0` を末尾に追加します。最初の新形式は取下げ・失効も含めて使用済みの最大メジャーの次の `x.0.0` です。旧 `2.x` があれば `3.0.0` です。以降の行は版番号の昇順で、同じ版番号やコミットは再利用できません。

- 新旧の判定には一覧行の `fdl:version` の有無を使います。旧行はこの値が版番号で、`name` があれば同じ値です。旧行は先頭にだけ置けます。新行の版番号は `name` にだけ書きます。
- 旧行の `path` は `commits/<commit>.json` または `datapackage-<commit>.json` です。有効な目録は SHA-256、名前、コミットと登録 ID を照合します。旧目録では `fdl:id` も読めます。両方の ID があれば一致が必要です。旧目録の表には `fdl:files` 配列が必要です。旧目録、固定 REST、データと添付は書き換えません。
- 旧行の `fdl:withdrawn` は空でない取下げ理由です。取下げ・失効済みの版は読み取り対象から除外します。旧版だけの一覧に `id` や `$schema` がなくても、登録 ID とすべての有効な目録を照合した後にヘッダーを補えます。有効な版がなければ移行できません。
- 旧版の公開記録と取下げ・失効記録を一覧と照合します。旧版に `previous` や `recovery.json` は要求しません。初回に `commits/legacy.json` に元の一覧、SHA-256、登録 ID、新形式の最初のコミットとその目録の SHA-256 を保存します。復旧用にこの記録と `commits/ID` を保持します。
- 新形式のスナップショットと固定 REST を用意し、`releases/2.0.0.json` に版番号を予約します。最初の新形式の `previous` は使用済みの最大の旧版番号です。最後に旧一覧が変わっていないことを条件に `datapackage.json` を更新します。

## キャッシュと不変性

次の参照は読み取るたびに再検証します。

- `datapackage.json`（`no-cache`）
- `commits/HEAD`（`no-cache`）

固定目録、固定版 REST 応答、メタデータとデータファイルは長期キャッシュできます。失効しても取得済みのコピーは取り消せません。

## 公開の記録

公開時は `releases/<version>.json` を条件付きで作成してから一覧を更新します。版の情報に加え、2 回目から `previous` に直前の版番号を記録します。これにより通常の公開時はオブジェクト一覧を取得せずに途中の欠落を検出できます。失効時も `releases/<version>.expired.json` に UTC の失効日時を記録してから一覧を更新します。これらの記録は変更せずに保管します。`fdl host repair` は予約済みの識別情報と有効な版の目録を照合し、記録から一覧を作り直します。一覧から記録を補う処理はありません。

`fdl host expire` は、保持するバージョンと未公開の転送済みコミットが参照するファイルを保護します。共有ファイルの整理後、カタログと目録の削除前に、コミット ID、バージョン番号、目録のハッシュを `expiration/<commit>.json` に保存します。再開時はこの記録を確認します。記録がない時点で必要な目録や Iceberg メタデータが欠けている場合は削除を中止します。

初回 push は公開先の `commits/ID` に `name` と `id` を JSON で記録します。作成には条件付き書き込みが必要です。公開先の名前と ID は変更できません。失効後も版番号とコミットの対応を保持します。予約と公開履歴を削除しないでください。ストレージ全体の削除や所有者移転をまたぐ名前の予約はレジストリ側で管理します。

`fdl push`、`fdl publish`、`fdl host repair`、`fdl host expire --yes` は、配信先への書き込みが重ならないように `.fdl-publish.lock` を使います。ローカルでは一時ファイルを作ります。S3 では JSON に所有者の UUID（`owner`）、取得時刻（`acquiredAt`）、実行元（`source`）を記録し、書き込み中は約 10 秒ごとに `heartbeat` を更新します。解放時は条件付き PUT で `owner` を `null` にします。強制終了後の復旧は[公開の手順](/ja/guides/publishing)を参照してください。

## コミットの目録

コミットの目録は公開先のルートに置きます。文書や資産の相対パスはこのルートを基準に解決します。

コミットの目録は `https://fdl.queria.io/schemas/v2/manifest.json` に従います。Data Package の記述項目を利用しますが、テーブルに `path` や `data` がないため Data Package 2.0 への完全準拠はうたいません。標準プロパティ（`id`・`name`・`title`・`description`・`keywords`・`languages`・`homepage`・`created`・`licenses`・`sources`・`contributors`・`resources`）にデータセットの基本メタデータを置き、FDL 独自の拡張には `fdl:` + lowerCamelCase を使います（詳しくは[メタデータと出力](/ja/spec/metadata)を参照してください）。

### テーブルの resource

- すべてのテーブルの resource は、`type: "table"`、`format: "parquet"`、`mediatype: "application/vnd.apache.parquet"`、`schema` を持ちます。`type: "table"` の無い resource はテーブルではありません。
- `name` は `fdl add` で `main` に取り込んだテーブルも含め、**常に `<schema>.<table>`（例：`main.sales`）の完全修飾名**にします。
- 新しいコミットのテーブルには `path` と `fdl:files` を書きません。ファイル、列、削除した行、統計は Iceberg から取得します。バージョン一覧や文書の `path` は引き続き使えます。
列 ID、採番済みの最大 ID、精密な型、入れ子の構造は Iceberg に記録します。固定版の REST カタログから物理スキーマを取得します。目録には列名、一般的な型、説明、キーを残します。表のないパッケージでは Iceberg を参照する必要はありません。

書き手には `commits/<commit>/recovery.json` が必要です。`commit` と、必要に応じて `catalog`（保存した DuckLake データベース）、`parent`、`base`、`files`（元の相対パス）、`deletes`（DuckLake の削除元）を記録します。目録のハッシュはこの記録を含みません。復元には信頼できる保存先を使います。読み手には不要です。

### コミットの目録に記録するキー

テーブルの制約は Table Schema 2.0 に合わせて `schema` の下に記録します。

- `schema.primaryKey`: 列名の配列（NULL と重複を許しません）
- `schema.uniqueKeys`: 列名配列の配列（構成する列のいずれかが NULL の行は検査から除きます）
- `schema.foreignKeys`: `{ "fields": [...], "reference": { "resource"?: "<schema>.<table>", "fields": [...] } }` の配列（自己参照は `resource` を省略します。参照先の列は主キーまたは一意キーである必要があり、全列に値がある行には参照先の行が必要です）

`fdl:unchecked` には、コミット時に検証できなかった制約の種類（`primary_key`・`unique_keys`・`foreign_keys`）を記録します。空配列の場合は、宣言されたすべてのキーが検査を通過したことを意味します。

### 名前付きファイルのリソース

[名前付きファイル](/ja/guides/publishing#名前付きファイル)は `name` で探し、パッケージのルートから `path` を解決します。内容が同じファイルは保存先を共有します。

```json
{
  "name": "financials",
  "path": "assets/<SHA-256>",
  "bytes": 2048,
  "hash": "sha256:<SHA-256>",
  "format": "yaml",
  "mediatype": "application/yaml"
}
```

### 文書とアセットの resource

ガイドと表の行が参照するファイルも `assets/<SHA-256>` に保存します。ガイドの名前には元のパスを使います。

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
| `created`・`fdl:author`・`fdl:message` | コミットの時刻・作者・メッセージ |
| `fdl:gitHead` | チェックアウトしていた Git のコミットハッシュ（ある場合） |
| `fdl:restored` | 内容を復元した元のコミット（ある場合） |
| `dependencies` | データの作成に使った上流データセットの固定バージョン |

## Iceberg メタデータと静的 REST カタログ

`latest` は `fdl url` またはバージョン一覧で一度だけ解決し、同じ版の全テーブルを `<url>/rest/<commit>` から読みます。表がある場合に限り、コミットごとに固定版の Iceberg REST カタログを 1 つ作成します。

FDL は、すべてのテーブルについて **Apache Iceberg Format Version 3** を書き出します。

- テーブルメタデータは `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json` に置きます。
- データファイルは公開先の読み取り用 URL の下の完全な URL で指します。
- DuckLake の削除ファイルは、Puffin ファイル（`data/deletes.puffin`）内の Iceberg v3 削除ベクタに変換します。
- トップレベルのジオメトリ列は、Parquet フッターの CRS を保ったまま Iceberg v3 の `geometry` 型として公開します。
- ローカルのフォルダ（GitHub Pages に配備するフォルダを含む）では、`namespaces` をファイルとディレクトリの両方にできないため、一覧は各ディレクトリ内の `index.html`（例：`namespaces/index.html`）に書きます。HTTP サーバーはディレクトリへのリクエストに `index.html` を返す必要があります。

### カタログからテーブルを読む

Iceberg v3 に対応したクライアントは、カタログの URL とテーブル名で公開テーブルを読めます。たとえばコミットを固定して `main.sales` を読む場合、接続先は `<host>/rest/<commit>` です。この URL の下にある `v1/config` を読み、`v1/namespaces/main/tables/sales` からテーブルの情報を取得します。どちらのリクエストにも Data Package のファイルは不要です。

読み手は次の手順でコミットを固定します。

1. 有効な版を選び、その `fdl:commit` をすべての表で使います。接続先は `rest/<commit>` です。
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

データファイルは不変で、バージョンの間で共有されます。`fdl add` で取り込んだテーブルは `tables/` の下に置きます。DuckLake データセットでは、`fdl config ducklake --path` に指定した相対プレフィックスの下に置きます。

## 公開先に必要なこと

- **読み取り**：読み取り用 URL の下のファイルを HTTP(S) の `GET` とバイト範囲（`Range`）リクエストで配信すること。ブラウザのリーダー（Icebird や DuckDB-Wasm など）から読む場合は、`GET`・`HEAD`・`Range` を許可し、`Content-Length`・`Content-Range`・`Accept-Ranges` を公開する CORS ヘッダも必要です。
- **認証（任意）**：非公開・エンタープライズ運用では、同じ静的ファイル配置の手前に認証プロキシやゲートウェイを置けます（[認証情報](/ja/spec/credentials)を参照してください）。
- **書き込み**：読み取り・書き込み・条件付き PUT（`If-None-Match` / `If-Match`）が必要です。`fdl push` と `fdl publish` はファイルの一覧を取得しませんが、Amazon S3 は一覧の権限が無いと、存在しないファイルに 404 ではなく 403 を返します。`fdl host repair` と `fdl host expire` には一覧の権限、`fdl host expire` には削除の権限も必要です。

## 前方互換性

未知の任意プロパティは無視します。新しい行では `fdl:version`、`fdl:catalog`、`fdl:withdrawn` を使いません。`fdl:expiring` はどの行でも拒否します。
