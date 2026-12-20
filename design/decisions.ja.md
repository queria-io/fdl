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

### 5. リリースの目録（2026-12-20）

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

## 未決事項

- バージョンの付け方
- 名前解決と、使う側のコマンド（install、update、ロックファイル、レジストリ）
- GC と保持期間。datapackage.json の一覧だけでは付属ファイルを拾えないことが分かっています。参照している列を読む必要があります
- VIEW の読み方。Iceberg の view メタデータも書くか、どの読み手で実行できるか。定義は `fdl:` 拡張に置きます（決定5）
- 既存の DuckLake のデータセットから移す処理を、FDL に持つか別の道具にするか
- `fdl export --site` の要否
- コピーしたフォルダの URL を書き換えるコマンドの名前
- 取り込み処理と DuckDB 依存の切り分け
- iceberg-rust を使う場合の、削除ビットマップのエンコード
