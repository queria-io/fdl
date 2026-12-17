---
title: 静的データベースの設計
description: CSV から持ち運べる表を作り、ファイルを配布し、更新後も同じ問い合わせ結果を再現します。
---

次の FDL の設計案です。配布中の実装については[現行の CLI](/ja/reference/cli) と[保存形式の仕様](/ja/spec)を参照してください。以下のコマンドを組み合わせた手順はまだ実行できません。

## 何を固定するのか

静的データベース（Static Database）は、利用者が問い合わせを実行できるようにあらかじめ用意したファイルの集合です。1つのリリースに、一緒に使う表、説明、依存先、必要な索引を固定します。利用者は公開後に自由に問い合わせを組み立てられます。ローカルのディレクトリや HTTPS 経由で開くことも、同じリリースをサーバーから API で提供することもできます。

配布元は静的ファイルを配信します。必要な部分に絞って取得するには、HTTP Range に対応するか、ファイルを適切な大きさに分割します。集計によっては列全体を転送します。想定する用途は、読み取りが中心で更新に一定の間隔を置けるアプリケーションです。利用者からの書き込みをその場で処理するトランザクション機能は提供しません。

## 表を作る

親ディレクトリに次の `places.csv` を用意します。

```csv
postal_code,town
0012345,East
0012345,West
```

想定するコマンドは次のとおりです。

```bash
fdl init places
cd places
fdl add ../places.csv --table main.places --type postal_code=string
fdl build
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
fdl preview
```

| 操作 | 利用者が確認できること |
| --- | --- |
| 初期化 | レジストリに接続せずローカルにプロジェクトを作ります。既存のプロジェクトは上書きしません。 |
| 追加 | 入力元、論理名、列の型を記録します。推論した型は確認できるようにし、明示した型を優先します。 |
| ビルド | 入力を検証し、信頼する変換処理を実行して `dist/` に配布候補を揃えます。失敗しても前回の成果物を使えます。 |
| SQL とプレビュー | 手元の成果物を読み取り専用で開きます。両方の町域、列の型、出典を確認できます。プレビューの既定の接続範囲はローカルに限ります。 |

作成者は生成手順、SQL、テスト、開発用の依存関係を管理します。配布物には利用者に必要なデータとメタデータを入れます。認証情報、作業用データベース、ビルドスクリプトを自動で同梱しません。パッケージを開くときに作成者のビルド処理を実行してはいけません。

## ファイルを読み取ってみる

Python と `duckdb` パッケージがあれば、次の例を実行できます。自分で作った信頼できる目次と小さなファイルを使います。配布物を移動しても読めることを確認するための例です。外部入力を受け付ける汎用の読み取り処理には使わないでください。

```python
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

with TemporaryDirectory() as tmp:
    root = Path(tmp) / "dist"
    root.mkdir()
    table = root / "places.parquet"
    source = Path(tmp) / "places.csv"
    source.write_text("postal_code,town\n0012345,East\n0012345,West\n", encoding="utf-8")
    with duckdb.connect() as writer:
        writer.read_csv(str(source), dtype={"postal_code": "VARCHAR"}).write_parquet(str(table))

    resource = {
        "name": "main.places", "type": "table", "format": "parquet",
        "path": table.name,
        "hash": "sha256:" + hashlib.sha256(table.read_bytes()).hexdigest(),
    }
    descriptor = {"name": "places", "version": "1.0.0", "resources": [resource]}
    (root / "datapackage.json").write_text(json.dumps(descriptor), encoding="utf-8")

    moved = root.rename(Path(tmp) / "copy")
    manifest = json.loads((moved / "datapackage.json").read_bytes())
    entry, = manifest["resources"]
    path = moved / entry["path"]
    assert entry["hash"] == "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    with duckdb.connect() as reader:
        rows = reader.execute(
            "SELECT town FROM read_parquet(?) WHERE postal_code = ? ORDER BY town",
            [str(path), "0012345"],
        ).fetchall()
        assert rows == [("East",), ("West",)]
        print(rows)
```

実行結果は `[('East',), ('West',)]` です。目次には [Data Package](https://datapackage.org/standard/data-package/) の項目を使います。`main.places` を SQL の2つの識別子として扱うのは FDL の規則です。この例ではパスを直接読みます。クライアントがパッケージに `places` という別名を割り当てると、`places.main.places` として参照できます。

## 配布して更新する

1. **手元でビルドする。** CSV は標準の取り込み処理で読みます。SQL や dbt からも同じ論理表を作れます。既存の表は、完全なスナップショットが不変で、アクセス可能な状態で保持されるなら、その場で参照できます。条件を満たさなければ、持ち運べるコピーを作るか、ビルドを続けられない理由を示します。
2. **配布先を指定する。** リリースに必要なファイルだけを転送します。転送しても公開範囲は広がりません。利用者は目次の URL から直接開けます。名前の登録は任意の独立した操作です。
3. **リリースを固定する。** 利用者は目次のハッシュと解決済みの依存先を記録します。参照先のファイルも個別に保護します。同じ URL のファイルが差し替わっても目次のハッシュだけでは検出できません。ファイル全体の検証と、取得した範囲の検査を区別して報告します。
4. **行を訂正する。** `East` を `East Park` に直し、新しいリリースを作ります。変わらない不変ファイルは再利用します。影響を受ける索引は新しいデータから作り直します。全体を検証してから、最新のリリースを示す参照を条件付きで更新します。競合したら処理を止めて参照を読み直します。
5. **再現する、または切り戻す。** 以前のリリースを固定した利用者には `East` が見えます。明示的に更新すると `East Park` が見えます。切り戻すときは保持中のリリースを選び直します。不要ファイルの削除時には保持対象を保護します。手元のロックだけでは外部ホストの保存期間を延ばせません。参照先が失われた場合や撤回された場合は、その旨を伝え、最新のリリースには自動で切り替えません。

## 最初に実装する範囲

| 段階 | 合格条件 |
| --- | --- |
| 持ち運べる表 | CSV から2ファイルを生成します。別のディレクトリで Python と JavaScript がそれぞれ読み取れます。先頭ゼロ、NULL、重複行、列順を維持し、破損を検出します。 |
| 再現できる更新 | 2つのリリース、2つの表、派生パッケージを使います。更新を中断し、新旧が混在しないこと、依存の明示更新、保持と切り戻しを検証します。 |
| 静的検索 | アプリケーションの API を止めた状態で静的配信元をブラウザから検索します。SQL と結果を照合し、初回と再検索の要求数、転送量、所要時間を記録します。 |

これらの結果を出発点に設計します。従来の CLI、カタログの配置、メタデータ DB との互換性は要件に含めません。プロジェクトの設定形式、コマンド名、カタログへの接続方法、索引形式は未決定です。最初の段階とこの実行例には、アカウントも特定のカタログサービスも必要ありません。
