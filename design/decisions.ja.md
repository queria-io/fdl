# FDL v2 の設計判断

[English](decisions.md)

FDL v2 の設計で決めたことを記録します。ここにある項目だけを前提に仕様と実装を書きます。決定を変えるときは、元の項目を消さずに「#N を置き換える」とした新しい項目を追加します。

## 決定

### 1. 対象と配布先（2026-12-20）

最初の対象は既存の FDL データセットです。最終的には、GitHub Pages、Cloudflare Workers の static assets、セルフホストのオブジェクトストレージなど、静的ファイルを置ける場所ならどこにでも、誰でもデータセットを配布できるようにします。配布物は HTTP の GET と Range だけで読めるようにします。

### 2. 配布用メタデータの URL（2026-12-20）

Iceberg v3 のメタデータは絶対 URL でデータファイルを指します。この URL は、FDL が置き場所に合わせて書きます。書くのは publish のときと、コピーしたフォルダを書き換えるときです。release 直後の成果物には URL を書きません。相対パスを使える Iceberg v4 は待ちません。

- 採らなかった案: 相対パスを使う独自形式。標準の Iceberg の読み手で読めなくなるため
- 根拠: マニフェストと Puffin にも絶対 URL が入ります。metadata.json だけを書き換えても、置き場所を移せません（検証済み）

### 3. ビルドは持たない（2026-12-20）

FDL は、データを作る処理（dbt、SQL モデル、スクリプトの実行）を持ちません。CSV・JSON・Parquet など、DuckDB で読める単一のファイルを1つの表として取り込む処理だけを持ちます。

### 4. 編集の履歴は持たない（2026-12-20）

FDL は commit・branch・merge を持ちません。扱う単位はリリースだけで、リリースは親リリースへの参照を持ちます。`fdl release` が内容を確定させ、`fdl publish` が公開します。リリースだけ作って公開しない状態も置けます。ソースの履歴は git などで管理します。DuckLake の metadata.db の保存と、主キーによるマージは FDL から外します。

### 5. リリースの目録（2026-12-20、VIEW は決定37で置き換え）

リリースの目録は、Data Package 2.0 の datapackage.json 1つです。表ごとに resource を1つ立てます。`path` には Parquet の相対パスを並べ、`schema` には列を書きます。列 ID、削除ファイル、VIEW、親リリースは `fdl:` で始まる拡張の項目に入れます。目録には URL を書きません。

- 採らなかった案: 独自の version.json と tables.json

### 6. `_meta` スキーマ（2026-12-20）

SQL から見えるメタデータは `_meta` スキーマに置きます。中身はリリースの datapackage.json から生成します。publish のときに、データの表と一緒に Iceberg の表として書き出します。

### 7. 説明を書く場所（2026-12-20）

表と列の説明は、datapackage.json に直接書いても、表ごとの `*.fdl.yml` や `*.fdl.md`（frontmatter と Markdown）に書いてもかまいません。リリースのときに、これらを1つの datapackage.json にまとめます。

### 8. 重複はエラー（2026-12-20）

同じ項目が2か所以上に書かれていたら、まとめる処理はエラーで止まり、書かれていたすべての場所を表示します。どちらを優先するかの順位は持ちません。

### 9. まとめる時点（2026-12-20）

ソースを1つの datapackage.json にまとめるのは `fdl release` のときです。`fdl check` は同じ処理をリリースを作らずに実行し、`fdl preview` はリリース前の表を表示します。

### 10. 配置（2026-12-20）

```text
versions/<V>/datapackage.json   リリースの目録（URL を含まない、不変）
versions/<V>/catalog/…          その置き場所の URL で書いた Iceberg メタデータと _meta
tables/…                        リリース間で共有するデータファイルと削除ファイル
assets/…                        共有する付属ファイル
```

- ディレクトリ名には技術名（`iceberg/`）を使わず、`catalog/` とします
- `index.json` は置きません。表の一覧は datapackage.json が持ちます
- 置き場所には datapackage.json を最後に書きます。読み手は datapackage.json から入ります。順番は、データファイル → `catalog/` → datapackage.json です。名前やバージョンからリリースを指す方法は未決です
- 既存の DuckLake のデータセットを移すときは、削除ファイルを Puffin の削除ベクトルに変換し、元の Parquet は書き直しません
- ファイルの取り込みや出力の検証など、FDL がデータを読む処理では DuckDB 2.x を使います。配布物を読む側に要るのは、標準の Iceberg の読み手だけです。DuckDB 1.5.3 では、削除を適用した後の行数が並列実行で変わりました

### 11. コマンド（2026-12-20）

作る側の流れは `init` → `add` → `docs init` → `check`・`preview` → `release` → `publish` です。名前は仮のもので、使う側のコマンドを決めた後にまとめて確定します。

| コマンド | 役割 |
| --- | --- |
| `fdl init` | datapackage.json、README.md、.gitignore を作る |
| `fdl add` | 単一のファイルを表として取り込む |
| `fdl docs init` / `fdl docs validate` | 表ごとの説明ファイルを生成し、検査する |
| `fdl check` | ソースをまとめて検査する |
| `fdl preview` | リリース前の表と説明を表示する |
| `fdl release VERSION` | 確定させ、不変のリリースにする |
| `fdl publish URL` | 置き場所に送り、その URL で `catalog/` を書く |

### 12. profile と検索の索引（2026-12-20）

FDL はリリースのときに profile（列の統計とサンプル行）を計算し、`_meta` に書きます。検索の索引は最初の実装に含めず、後で検討します。

### 13. ブランチの無い commit（2026-12-20、決定4の一部を置き換える）

FDL は commit を持ちます。履歴は親の参照をたどる一本道です。古い版を直すために、古い commit を親にすることはできます。名前付きのブランチ、merge、clone、pull は持ちません。

### 14. ライフサイクル（2026-12-20、決定9と決定11の流れを置き換える）

1. 更新: `fdl add` か外部の道具でデータを作り、ストレージに置く
2. `fdl commit`: 表ごとのファイル一覧を読み（DuckLake のカタログから。決定18）、説明のソースをまとめ、profile を計算し、親の参照を持つ datapackage.json を書く
3. `fdl push`: commit を置き場所に送り、その URL で `catalog/` を生成する。push しただけの commit は ID でしか読めない
4. `fdl publish <commit>`: push 済みの commit に番号を付け、一覧に載せ、最新にする。データは送り直さない

commit を公開するとその中身全体が公開されるので、新しい commit を公開せずに、古い commit だけを公開できます。`fdl check` と `fdl preview` は、commit せずにまとめる処理を実行します。

### 15. バージョンの番号（2026-12-20）

番号は semver です。`fdl publish` が、前に公開した版との差から番号を決めます。行だけが変わったら patch、表や列を足したら minor、消したり型を変えたりしたら major です。作る人は上げ幅を大きくすることだけができます。使う側は、固定（`@1.4.27`）、互換の範囲（`@^1`）、最新（`@latest`）から選びます。

### 16. 置き場所に既にあるファイル（2026-12-20）

置き場所に既にあるデータファイルは、送らずに参照します。`path` は置き場所のルートからの相対パスのままです。`fdl commit` は、サイズ、Parquet のフッター（Range で読む）、ETag だけを読みます。別の置き場所にあるファイルは参照できません。

### 17. 置き場所の設定（2026-12-20）

置き場所は、ソースの datapackage.json の `fdl:publish` に名前付きで書きます。`fdl commit` がこの項目を取り除くので、commit した目録には URL が残りません。認証情報は環境変数で渡します。

### 18. DuckLake の読み取りと承認（2026-12-20）

FDL は、DuckLake のカタログを `fdl commit` の入力として読みます。読むのは今の状態だけで、履歴は使いません。公開前の承認の手続きは置き場所の側の機能にし、FDL には持たせません。FDL は `fdl publish` と `fdl diff` を持ちます。

### 19. commit ごとの配置（2026-12-20、決定10の配置を置き換える）

```text
datapackage.json                 バージョン一覧（Data Package の Data Catalog）
commits/<ID>/datapackage.json    commit の目録（URL を含まない、不変）
commits/<ID>/catalog/…           その置き場所の URL で書いた Iceberg メタデータと _meta
tables/…                         commit 間で共有するデータファイルと削除ファイル
assets/…                         共有する付属ファイル
```

push した時点の commit にはまだ番号が無いので、ディレクトリは commit ID で切ります。ルートのバージョン一覧は `profile: data-package-catalog` を使います。1つの resource が公開した1つの版で、commit の目録への `path`、`hash`（バイト列の SHA-256）、`fdl:version`、任意の印 `fdl:default`（最新）と `fdl:withdrawn` を書きます。`fdl publish` はこのファイルだけを書き換えます。書く順番など、決定10の他の項目はそのままです。

### 20. フェデレーション（2026-12-20）

レジストリは、データセットをバージョン一覧の URL で載せ、データを複製しません。レジストリに載るデータセットは、すべて静的なデータベースとして読めるものに限ります。更新は、読む側がバージョン一覧を（ETag 付きで）読み、`hash` を比べて検出します。FDL は通知の機能を持ちません。確認し直しを依頼する手段は、レジストリが FDL の外で用意してかまいません。Harvesting は FDL 互換のレジストリ同士に限ります。`handle/dataset@version` の形はレジストリを経由し、`./`、`../`、`/`、URL のスキームで始まるものはパスとして読みます。

レジストリのプロトコルには、任意の ping を定めます。レジストリは `POST <レジストリ>/ping` でバージョン一覧の URL を受け付けてかまいません。受け付けるのは登録済みの URL だけで、送られた内容を信用せず、自分でバージョン一覧を読み直します。そのため認証は要らず、URL ごとに回数を制限します。`fdl:publish` に `registries` を書いた場合、`fdl publish` はそれぞれに ping を送ります。ping が失敗しても publish は失敗にせず、警告を出します。

### 21. 目録を置き場所のルートに置く（2026-12-20、決定19の配置を置き換える。目録の置き場所は決定42で置き換え）

```text
datapackage.json               バージョン一覧
<ID>.datapackage.json          commit の目録（URL を含まない。どの置き場所でも同じバイト列）
tables/…  assets/…             共有するデータファイルと添付ファイル
catalog/<ID>/<表>/metadata/…   その置き場所の URL で書いた Iceberg メタデータ
```

Data Package は、相対パスを目録のあるディレクトリから解決し、`../` を認めません。目録をルートに置けば `tables/…` が標準の道具でもそのまま解決できるので、目録は1つで済み、その `hash` はどの置き場所でも同じになります。バージョン一覧の各項目には、その版の Iceberg メタデータのディレクトリを `fdl:catalog` として書きます。読み手は決め打ちのパスではなくこの項目をたどります。そのため、新しい URL に移るときは、Iceberg メタデータを新しいディレクトリに書いてからバージョン一覧を書き換えればよく、読まれている最中のファイルを上書きせずに済みます。添付ファイルは1ファイルを1つの resource として目録に載せ、目録だけで参照を集められるようにします。

受け入れる制約: バージョン一覧は唯一書き換わるファイルなので、条件付きの書き込みができない置き場所では書き手を1つにする。CDN のキャッシュで新しい版が届くのが遅れることがある。Iceberg のファイルは `hash` で守られない。コピーしたフォルダは FDL で URL を書き換える必要がある。push した commit ごとにルートの目録が1つ増える。

- 採らなかった案: FDL 独自の原本と、置き場所ごとに絶対 URL を入れて生成する標準の目録の2本立て。目録の `hash` が置き場所ごとに変わるため

### 22. 実装の言語（2026-12-20。2026-12-17 に決定済み）

FDL v2 は Rust で書きます。Iceberg のメタデータ、マニフェスト、Puffin は、REST Catalog を使わずに iceberg クレートで書きます。ファイルの取り込みには、duckdb クレートで DuckDB を使います。v2 が置き換えるまでは Python の CLI が今の FDL で、v2 は `v2` ブランチで開発します。

### 23. 目録の拡張項目と名前（2026-12-20）

- commit ID は UUIDv7
- 最初に公開する版は 1.0.0
- `fdl:publish` の置き場所は `url`（配信される場所）と `dir`（FDL が書き込む場所）を持つ。オブジェクトストレージの設定は未定
- Iceberg メタデータは `catalog/<ID>/<表>/metadata/` に `v1.metadata.json` の名前で置く
- commit の目録で使う FDL の拡張項目:

| 項目 | 置く場所 | 内容 |
| --- | --- | --- |
| `fdl:commit` | package | commit ID |
| `fdl:parent` | package | 親 commit の ID |
| `fdl:files` | resource | データファイルごとの `path`、`bytes`、`hash`、`rows` |
| `fdl:lastColumnId` | resource | これまでに振った列 ID の最大値。ID を使い回さないため |
| `fdl:id` | field | Iceberg のフィールド ID |
| `fdl:type` | field | Iceberg の型 |

### 24. 削除された行（2026-12-20）

DuckLake の表で削除された行はデータファイルに残し、`fdl push` が表ごとに1つの Puffin ファイルに Iceberg の削除ベクトルとして書きます。表の中身は Iceberg の読み手が返すものです。resource の `path` にあるファイルを直接読む道具には、削除された行も見えます。削除された行の無いファイルにしたい作り手は、commit の前に DuckLake 側でファイルを書き直します。

DuckLake が書いたファイルは、書かれた場所のまま参照します。`fdl:files` のそれらの項目は `bytes` と `rows` を持ち、`hash` は持ちません。`fdl push` はサイズで照合します。パーティション分けした DuckLake の表は、パーティションの無い Iceberg の表として書きます。

### 25. データファイルは `fdl:files` にだけ書く（2026-12-20）

commit の目録の resource は `path` を持ちません。データファイルは `fdl:files` に1回だけ書き、目録の `$schema` には Data Package 2.0 ではなく FDL のプロファイル（`https://fdl.queria.io/profiles/2/datapackage.json`）を書きます。名前・説明・`schema.fields` は Data Package と同じ書き方のままです。目録は Data Package の検証を通りません。表の中身は Iceberg で読みます。

1つの表に数百のファイルを持つデータセットがあり、`path` と `fdl:files` の両方に書くと目録が2倍になっていました。`path` に書いたファイルは、直接読む道具に削除された行も見せていました（決定24）。

- 採らなかった案: `path` に特殊な文字列を入れる。標準の道具はそれをファイルとして取りに行くため

### 26. Iceberg に対応する型が無い列（2026-12-20）

JSON の列は、Iceberg の文字列として配り、Data Package の型は `any` にします。geometry の列は、FDL が使う Iceberg のライブラリにまだ geometry 型が無いので、WKB を入れた Iceberg の binary として配ります。ライブラリが対応したら Iceberg v3 の geometry 型に切り替え、該当するデータセットのメジャーバージョンとして出します。

### 27. 説明は tabledoc の JSON で受け取る（2026-12-21、決定7・8・9を置き換える。決定29で置き換え）

表と列の説明は、[tabledoc](https://tabledoc.queria.io/) で書きます。FDL は説明のファイルを読まず、`tabledoc export --json` が書く JSON（`https://tabledoc.queria.io/schemas/description/v1.json` に従うもの）を1つ受け取ります。ファイルを集める処理、重複の検査、言語の扱い、dbt からの読み取りは tabledoc が持ちます。そのため FDL には `*.fdl.yml`・`*.fdl.md`、説明をまとめる処理、`fdl docs`・`fdl check`・`fdl preview` を置きません。

- 採らなかった案: 説明を Data Package のキーで書く。多言語の値、列の意味（`entity`・`dimension`・`granularity`）、集計の定義（`metrics`）、別名、収録範囲を書けず、ほとんどが `fdl:` の拡張になるため
- 採らなかった案: FDL が tabledoc の YAML を読んで変換する。tabledoc と同じ処理を Rust でもう1つ持つことになるため
- 未決: 説明の JSON を commit の目録にどう載せるか

### 28. `_meta` は FDL が説明から作る（2026-12-21）

`fdl commit` が説明から `_meta` の表を作り、データの表と一緒に配ります。表の形は、tabledoc が DuckLake に書いていた `_tabledoc` の表と同じにします。データセットは DuckLake に `_tabledoc` の表を書くのをやめ、FDL は DuckLake のカタログを読むとき `_tabledoc` スキーマを読み飛ばします。

- 理由: 説明の出どころが1つになり、DuckLake を使わないデータセットでも同じ表が出るため。表の形を変えないので、今の読み手はそのまま読める
- 採らなかった案: tabledoc が DuckLake に書いた表を、FDL がほかの表と同じように配る。説明が DuckLake の中にしか無く、目録と検査から見えないため

### 29. tabledoc を FDL に取り込む（2026-12-21、決定27を置き換える）

表と列の説明の形式（tabledoc v1 の語彙）を FDL の仕様に取り込み、FDL が説明のファイルを直接読みます。tabledoc は v2 の公開後にアーカイブします。

- ファイル名: 表ごとに `<表>.fdl.yml` か `<表>.fdl.md` のどちらか1つ。両方あればエラー。`.fdl.md` は frontmatter に `.fdl.yml` と同じキーを書き、本文をその表のガイドにする。今の `*.tabledoc.yml` と `<表>.md` は変換して書き換える
- `$schema` は FDL の URL に移す
- FDL に移すもの: 説明ファイルを集める処理、JSON Schema とエラーの規則による検査、言語の扱い、ライセンスと識別子の一覧、dbt のモデルとの対応、文書の配置
- 移さないもの: DuckLake への書き出し（決定28で不要）、Markdown と静的サイトの書き出し（`fdl export --site` の未決事項に残す）
- 検査は、tabledoc ではできなかった表の実際の列との照合（`columns` と `primary_key` に書いた列が実在するか）を含める
- `fdl check` と `fdl preview` は、commit せずに読み込みと検査を実行するコマンドとして残す
- 採らなかった案: tabledoc の JSON を受け取るだけにする（決定27）。説明の道具が2つに分かれ、表の列と照合できないため

### 30. データセットの説明は datapackage.json、スキーマと表は `*.fdl.yml`（2026-12-21）

データセット全体の説明（タイトル、説明、ライセンス、出典、作成者、収録範囲など。今の `tabledoc.yml` の中身）は、ソースの datapackage.json に書きます。FDL の設定（`fdl:publish`、`fdl:ducklake`）も同じファイルに置きます。スキーマと表の説明は `*.fdl.yml` か `*.fdl.md` に書きます。

- 理由: 作る人が書くデータセットの情報と、表ごとの説明を、ファイルの種類で区別できるため

### 31. datapackage.json の多言語の値（2026-12-21）

ソースの datapackage.json の `title`・`description` など人が読む文字列は、`*.fdl.yml` と同じく、文字列か、BCP 47 のタグから文字列への対応（`{"ja": "…", "en": "…"}`）で書けます。文字列だけのときは `language` の言語として読みます。

- 理由: 表の説明と同じ書き方で、読む処理が1つで済むため。目録は FDL のプロファイルで検証する（決定25）
- 採らなかった案: 主言語の文字列と、ほかの言語を入れる `fdl:` の拡張に分ける。同じ多言語の値を2通りの形で扱うことになるため

### 32. 説明の対象はファイルの中に書く（2026-12-21）

`*.fdl.yml` と `*.fdl.md` は、説明する対象をファイルの中に書きます。表は `table: <スキーマ>.<表>`、スキーマは `schema: <スキーマ>` です。ファイル名と置き場所は自由で、対象の判定に使いません。

- `fdl commit` は実際の表の一覧と照合し、無い表やスキーマを書いた説明をエラーにする
- 同じ対象の同じ項目を2つのファイルに書くとエラー
- 理由: dbt のプロジェクトではモデルのフォルダとスキーマが一致せず、置き場所から判定するには dbt の設定を解析する必要があるため。ファイルを動かしても対象が変わらない
- 採らなかった案: ディレクトリ名と `index.fdl.yml` などの名前から判定する。上の dbt の問題があるため

### 33. dbt の説明の取り込み（2026-12-22）

ソースの datapackage.json に `fdl:dbt: {"manifest": "target/manifest.json"}` と書くと、`fdl commit` が dbt の manifest.json からモデルと列の `description`、主キーの制約、セマンティックレイヤーの entity・dimension・metrics を読みます。対象の表はモデルのスキーマと alias で決めます。`*.fdl.yml` と同じ項目が両方にあるとエラーです。設定したのに manifest が無いときもエラーにします。

- 採らなかった案: `dbt_project.yml` があれば設定なしで読む。manifest が無いときに黙って読まないことになるため
- ほかの道具からの取り込みは必要になってから足す。次の候補は DuckLake の `COMMENT ON` のコメント

### 34. バージョン一覧の書き込み（2026-12-22。history の読み込みは決定42で置き換え）

`fdl publish` は一覧を読んだときの ETag を覚え、条件付きで書きます（オブジェクトストレージでは `If-Match`、一覧が無いときは `If-None-Match: *`。ローカルのフォルダではロックファイル）。食い違ったら読み直し、自分の版を足し直して再試行します。書く前に旧版を `history/<時刻>.datapackage.json` に退避します。

- 理由: 同時に走った publish の版が両方残り、誤った publish を旧版から戻せるため
- 採らなかった案: 食い違ったらエラーで止める。CI で並んだ publish の片方が毎回失敗するため

### 35. 説明の目録への載せ方と `_meta` の作り方（2026-12-22）

- 目録: データセットの説明はトップレベルに、表の説明は resource に、列の説明は `schema.fields` に、言語ごとの対応に正規化して書く。目録は FDL のプロファイルで検証する（決定25）
- `_meta`: `fdl commit` が DuckDB で Parquet を書き、`_meta.<表>` という普通の resource として目録に載せる。push と Iceberg の生成はほかの表と同じ
- 語彙: tabledoc v1 から、使われていない `title_reading`・`issued`・`distributions`・`sql`・`depends_on` を外す（dataset-* の 1,283 ファイルで0件）
- 文書（ガイドと `documents`）は読み込んで検査するが、配る形は未決事項「添付ファイルを resource として書く形」で決める

### 36. 説明の読み込みの細部（2026-12-22）

- 言語を書いていない文字列は `und` として扱う。スキーマを書いていない表名は `main` のスキーマとして扱う
- ソースの datapackage.json の resource と列に書いた `title`・`description` なども説明として読む。`*.fdl.yml` と同じ項目が重なればエラー
- `repository` は datapackage.json に書く。Git から自動では埋めない
- 説明の無い表は既定で一覧に出す。datapackage.json に `"fdl:undescribed": "hidden"` があるときだけ、説明の無い表を `hidden: true` にする。表やスキーマに書いた `hidden` が優先し、スキーマの `hidden: true` は配下の表すべてに効く

### 37. VIEW は配らない（2026-12-22）

FDL は表だけを配ります。DuckLake の VIEW は commit に含めず、VIEW を対象にした説明はエラーにします。配りたい VIEW は、データセット側で表として作ります。

- 理由: VIEW の定義は SQL の文字列で、実行できる道具でしか開けないため。Iceberg の view はカタログが管理する前提で、ファイルから直接開ける道具が見当たらない
- 採らなかった案: commit のときに VIEW を実行して表として配る。中間の表に実体がある VIEW では、同じ行を2回持つことになるため
- 採らなかった案: 定義を `fdl:` 拡張に載せ、読み手が VIEW を作る。DuckDB でしか開けないため

### 38. オブジェクトストレージへの書き込み（2026-12-22）

`fdl:publish` の置き場所には、読み手が使う `url` と、書き込み先の `store` を書きます。`store` はローカルのフォルダか `s3://<バケット>/<接頭辞>/` です。S3 の API を受け付ける置き場所（S3、R2、GCS、MinIO など）に、FDL が直接書き込みます。認証情報と接続先は datapackage.json に書かず、AWS の標準の環境変数（`AWS_ACCESS_KEY_ID`、`AWS_SECRET_ACCESS_KEY`、`AWS_ENDPOINT_URL` など）から読みます。書き込みには OpenDAL を使います。

- 理由: 決定34の条件付き書き込みを FDL が行うため。v1 と同じ認証情報の渡し方で使えるため
- 採らなかった案: FDL はローカルのフォルダに書くだけにし、rclone などで同期する。条件付き書き込みが使えないため

### 39. publish は置き場所の目録を照合する（2026-12-22）

`fdl publish` は、置き場所にある commit の目録のハッシュを手元の commit と照合し、違えば止まります。

- 理由: 別の内容で push された commit を、手元の commit だと思って公開しないため

### 40. v1 から移すデータセットは同じ接頭辞に置く（2026-12-22）

v1 で配っているデータセットを v2 に移すときは、v1 と同じ接頭辞に v2 のファイルを書き足します。v1 と v2 のファイル名は重なりません（v1 は `fdl.json`・`HEAD`・`refs/`・`versions/`、v2 は `datapackage.json`・`commits/`・`catalog/`・`rest/`・`history/`）。DuckLake から来た表の Parquet は、v1 が置いた `tables/` のファイルを v2 の目録がそのまま指します。

- v1 の掃除（どの v1 バージョンからも辿れないデータファイルの削除）は v2 の目録を知らないので、v2 の目録があるデータセットでは止める。v1 をやめるまで止めたままにする
- 理由: データをコピーせずに移せて、移している間も v1 の読み手が動き続けるため
- 採らなかった案: 別の接頭辞に v2 を置く。データを全部コピーするので、容量と転送が倍になるため

### 41. 読み手はデータセット名とバージョンで読み、Iceberg の表は同一性を保つ（2026-12-22。REST の2組目の木と表の UUID の作り方は決定42で置き換え）

読み手はデータセットとバージョンを指定します。`catalog/<ID>/<表>/metadata/v1.metadata.json` や `tables/` のようなパスを組み立てません。

- ロックファイルには、データセット、解決したバージョン、commit ID、目録のハッシュを固定する。カタログの URL は控えで、読めなければデータセットのルートから同じ commit を引き直す。commit が無ければエラーにし、別のバージョンへ切り替えない
- 配布先が対応していれば（R2 や S3 などのオブジェクトストレージ）、push は commit ごとに静的な Iceberg REST Catalog を `rest/<ID>/v1/…` に書く。`config`、`namespaces`、`namespaces/<スキーマ>`、`namespaces/<スキーマ>/tables`、`namespaces/<スキーマ>/tables/<表>` の5種類で、`config` にはこの読み取りの API だけを書く。namespace はスキーマの1階層。フォルダや GitHub Pages は同じ名前のファイルとフォルダ（`namespaces` と `namespaces/…`）を置けないので、そこでは FDL のリーダーが表を解決する。バージョンを固定する読み手は `<url>/rest/<ID>` につなぐ
- 最新に追従する読み手は `<url>/rest` につなぐ。push は同じ応答を `rest/v1/<ID>/…` にも書き、publish はバージョンの一覧の後に `rest/v1/config` を条件付きで書き換える。その `overrides.prefix` は既定のバージョンの commit。書き換わるカタログのファイルはこれ1つなので、読み手が2つのバージョンの表を混ぜて見ることはない。REST の仕様では `prefix` が `<接続先>/v1/` の後ろに入るので、2つの入口はファイルを共有できない
- 表ごとの Iceberg の table UUID は commit をまたいで変えない。データセットと表の名前から作る。commit ごとにスナップショットを1つ足し、スナップショット ID と sequence number は commit の順に増やす。メタデータには今のスナップショットだけを持ち、前のバージョンを選ぶのは FDL の役目とする
- スキーマ名と表名は `[a-z_][a-z0-9_]*` に限り、主要なエンジンで引用符無しに使えるようにする。外れた名前は `fdl check` がエラーにする。列名は制限しない。元データや標準の列名をそのまま使うデータセットが多く、エンジンは引用符で囲めば受け付ける
- データの場所は `https://` のまま。読める読み手（DuckDB。DuckDB-Wasm は `ACCESS_DELEGATION_MODE 'none'` を付ける）を対応する読み手とする。クラウドのストレージしか読めないエンジンには、そのストレージに配布先を足して届ける
- 理由: v1 の読み手は並びを知っていたので、データセットがファイルを移したときに壊れた。table UUID が commit ごとに変わると、エンジンは版ごとに別の表として扱い、更新に追従できない。読み手がつないだ後に変えると、つないだ側が壊れる
- 確かめたこと: DuckDB 2.0.1 と PyIceberg が `config` の `overrides.prefix` に従った。DuckDB 2.0.1 で e_stat の 423 表を静的カタログ経由で読み、件数が v1 と一致した。R2 上で2つのバージョンのカタログがそれぞれのバージョンの行を返した。DuckDB-Wasm 2.0.1 で R2 上のカタログ経由で、CORS の設定を変えずに読めた
- 採らなかった案: `fdl install` の出力を、VIEW を並べた DuckDB のファイルにする案。DuckDB からしか使えない

### 42. 公開前の配置の見直し（2026-12-23、決定21の目録の置き場所、決定34の history の読み込み、決定41の REST の2組目の木と表の UUID の作り方を置き換える）

```text
datapackage.json                 バージョン一覧。ルートの目録はこれだけ
commits/<ID>.json                commit の目録（URL を含まない。どの置き場所でも同じバイト列）
history/<時刻>.json              書き換える前のバージョン一覧の写し
catalog/<ID>/<schema.table>/…    その置き場所の URL で書いた Iceberg メタデータ
rest/v1/config                   最新用の入口
rest/<ID>/v1/…                   commit ごとの静的 REST Catalog
tables/…  assets/…               共有するデータファイルと添付ファイル
```

- commit の目録は `commits/<ID>.json` に移す。決定21でルートに置いたのは、`tables/…` を Data Package の相対パスとして解決させるためだった。決定25で目録から resource の `path` が無くなり、標準の Data Package としては検証を通らなくなったので、その理由は無くなった。`fdl:files` のパスはデータセットのルートからの相対パスとする。ルートの `datapackage.json` はバージョン一覧の1つだけになる
- publish は `history/` を読まない。公開した版は一覧から消さず、取り下げは `fdl:withdrawn`、最新の切り替えは `fdl:default` で表す。次の番号は今の一覧だけから決める。`history/` は人が直すときの予備で、古い一覧を上からコピーして戻す使い方はしない
- 最新用の入口 `rest/v1/config` は `overrides.uri` に `<url>/rest/<最新のID>` を書き、`prefix` は書かない。クライアントは最新の commit の固定用カタログを読むので、REST の木は commit ごとに1組になる。publish がバージョン一覧の後に条件付きで書き換えるのは今までどおり
- `fdl init` がデータセットの ID（`fdl:id`、UUIDv7）を元の datapackage.json に書く。表の UUID は UUIDv5(データセットの ID, `<schema>.<table>`)。同じ名前の別のデータセットとは UUID がぶつからず、データセットの名前を変えても UUID は変わらない
- スナップショット ID は commit の時刻から作り、1本の commit の系列の中でだけ増え続ける。1つのデータセットの commit は1本の系列で作る。同じ親から同じミリ秒に作った2つの commit は、同じスナップショット ID になりうる
- 理由: commit のたびにルートのファイルが増えなくなる。バージョンの数の2乗で増えていた publish の読み込みが無くなる。commit ごとの REST のファイルが半分になる（e_stat の 423 表で 1,045 から 523）
- 確かめたこと: ローカルの HTTP サーバーで、DuckDB 2.0.1 と PyIceberg 0.12.0 が両方の入口から `overrides.uri` をたどった
- 採らなかった案: 番号ごとに一度だけ作る `releases/<バージョン>.json`。番号は一覧が既に持っている。一覧の更新に失敗する前に作った release と、取り下げた版を見分けられない
- 採らなかった案: `/` を含む `prefix` で1組の木を共有する。DuckDB と PyIceberg は受け付けたが、OpenAPI はパスパラメーターの中のエスケープしない `/` を禁じているので、今後のクライアントは符号化しうる

### 43. commit と公開の記録（2026-12-24、決定13に足す）

commit の記録は git に、公開の記録は npm に合わせます。

| 場所 | 項目 | 内容 | 手本 |
| --- | --- | --- | --- |
| commit の目録 | `created` | commit した時刻（UTC、ISO 8601）。Data Package の標準の項目 | git の日時 |
| commit の目録 | `fdl:author` | `name` と、任意の `email` | git の author |
| commit の目録 | `fdl:message` | 何を変えたか。末尾に git と同じ形のトレーラー（`Built-From: …` など）を書ける | git のメッセージ |
| commit の目録 | `fdl:gitHead` | ソースのリポジトリの HEAD。git の外では書かない | npm の `gitHead` |
| バージョン一覧 | `fdl:published` | publish した時刻 | npm の `time` |

- `fdl commit -m <メッセージ>` で書く。`-m` が無ければ端末ではエディタを開き、CI など端末の無い環境ではエラーにする。空のメッセージは受け付けない
- 作者の名前は環境変数、git の `user.name` の順に読む。どちらも無ければエラーにする。目録は公開されるので、git の `user.email` は自動では写さず、環境変数で渡したときだけ書く
- 表と説明が親と同じなら commit しない。この表の項目だけの違いは変更に数えない
- `fdl publish` は `created`・`fdl:author`・`fdl:message` をバージョン一覧にも写す。読み手は一覧だけで履歴を表示できる
- これらの項目が無い commit も有効とする。読み手は無いものとして表示する
- 理由: commit ID から分かるのは時刻だけで、誰が何を変えたかが残らない。データを作ったコードも、目録からはたどれない
- 採らなかった案: ソースの git の履歴だけに任せる。データだけが変わった更新は、git の履歴に残らないため

### 44. profile は JSON で持つ（2026-12-24、決定12の「`_meta` に書く」を置き換える）

profile は表ごとの JSON ファイルにします。`fdl commit` が作り、`profiles/<JSON の SHA-256>.json` に置き、commit の目録の resource から `fdl:profile`（`path`・`bytes`・`hash`）で参照します。

- 中身は v1 と同じ。行数、列ごとの統計・よく出る値・ヒストグラム、先頭の行、図形の範囲と見本を持つ
- 名前が中身のハッシュなので、変わっていない表のファイルを commit 間で共有する。データファイルと列が親と同じ表は、計算もし直さない
- 列の `type` には、commit の目録と同じ `fdl:type` を書く。非表示の表には作らない
- データを読めなかった表は、警告を出して profile なしで commit する
- profile は任意とする。読み手は無くても動くようにする
- 理由: 画面や検索の索引は、クエリエンジンを起動せずに1つの小さなファイルを読めればよい
- 採らなかった案: `_meta` の表にする。プレビューを出すだけでクエリエンジンが要る
- 採らなかった案: Iceberg の統計ファイル（Puffin）に入れる。標準の種類に、先頭の行やよく出る値を入れるものが無い
- 採らなかった案: commit の目録に埋め込む。変わっていない表の分も commit ごとに持つことになる

### 45. DuckLake の表で受け付けるもの（2026-12-24、決定18を補う）

- カタログ内データ（inlined data）の行や、カタログ内だけに記録された削除を持つ表は commit しない。行を持たない登録だけなら受け付ける。データセットは `DATA_INLINING_ROW_LIMIT 0` で書く
- `struct`・`map`・入れ子の `list` は、Iceberg の `struct`・`map`・`list` として配る。目録には子の列の ID・名前・型を再帰的に書く
- `int128`・`uint64` などの、Iceberg に対応する型が無い整数は受け付けない。エラーで表と列の名前を示し、データセットの側で `BIGINT` か `DECIMAL` に変換してもらう
- 理由: カタログ内の行は Parquet に無いので、Iceberg から読めない。FDL が書き出すと、FDL がデータを作ることになる（決定3）。DuckDB は `HUGEINT` を Parquet に倍精度の浮動小数点数で書くので、整数の型を付けて配れない
- 採らなかった案: FDL がカタログ内の行を Parquet に書き出す
- 採らなかった案: `int128` を `double` として配る。桁の大きい値が黙って丸められる

### 46. 公開したバージョンはすべて残す（2026-12-24）

FDL は公開したバージョンを自動では消しません。npm と同じく、一度公開した番号はいつでも読めるのが既定です。

- 古いバージョンを消すのは、データセットの持ち主が明示して実行したときだけとする。消した番号も一覧に残し、別の内容に付け直さない
- 公開していない commit と、どの commit からも参照されないファイルは、猶予の期間を過ぎれば消してよい。参照の有無は、データファイル・削除ファイル・添付ファイル・profile・Iceberg のメタデータのすべてで調べる
- 理由: 番号を固定した読み手が、ある日読めなくなることを防ぐ。変わっていないファイルは commit 間で共有するので、残しても増えるのは変わった分だけになる
- 採らなかった案: 既定で新しい N 個だけを残す。固定した読み手が、何もしていないのに壊れる

### 47. 最新を戻すことと、非推奨の印（2026-12-24、`fdl:withdrawn` の意味を限る）

どちらもバージョン一覧の印だけを変えます。ファイルは消さず、番号を固定した読み手はそのまま読めます。

- `fdl default <バージョン>` は `fdl:default` を移す。npm の `dist-tag` に当たる。前のバージョンに戻すときに使う
- `fdl deprecate <バージョン> -m <理由>` は `fdl:deprecated` に理由の文を書く。npm の `deprecate` に当たる。`--undo` で消す。画面や道具は理由を表示する
- 最新のバージョンは非推奨にできず、非推奨のバージョンは最新にできない。先にもう一方を実行してもらう
- 戻した後の `fdl publish` は、一番大きい番号から次の番号を決め、公開したバージョンを最新にする
- `fdl:withdrawn` と `fdl withdraw` は、公開してはいけないデータを含むバージョンのファイルを実際に消すときだけに使う（決定46）。v1 の `fdl withdraw` と同じ意味にする
- 理由: 誤ったデータを公開したとき、作り直しを待たずに読み手を前のバージョンへ戻せる
- 採らなかった案: 前の内容を新しい番号で公開し直す。内容が同じ番号が2つでき、どちらを使えばよいか分からない

## 未決事項

- データセット名から今のルート URL を引くレジストリと、ロックファイルの形式
- 添付ファイルを resource として書く形
- DuckLake の表のパーティションの扱い
- DuckDB に依存しないコアのライブラリを CLI から切り出すか
- `$schema` に書く FDL のプロファイルの公開
- 参照されないファイルを消すコマンド。datapackage.json の一覧だけでは付属ファイルを拾えないので、参照している列を読む必要があります
- `fdl export --site` の要否
- コピーしたフォルダの URL を書き換えるコマンドの名前と、同じストレージのまま新しい URL に移る方法（URL ごとにカタログのディレクトリが要る）
- 取り込み処理と DuckDB 依存の切り分け
- iceberg-rust を使う場合の、削除ビットマップのエンコード
