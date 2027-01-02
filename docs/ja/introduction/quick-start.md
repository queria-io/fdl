---
title: クイックスタート
description: 公開カレンダーと売上 CSV を SQL で結合し、手元に最初のパッケージを公開します。
---

この例では、公開カレンダーの 1.2.1 を使って売上を月別に集計します。公開先は自分のパソコンの `site/` です。アカウントやデータベースの設定は要りません。

## インストール

[uv](https://docs.astral.sh/uv/) を用意します。以下は macOS、Linux、WSL のシェル用です。初回はパッケージと拡張機能の取得にインターネット接続が必要です。

この例では CLI 0.56.0 を使います。0.55.0 には以下の `install` コマンドがありません。

```sh
uv tool install 'fdl-cli==0.56.0'
fdl install --help
```

PyPI に 0.56.0 がまだ表示されない場合は、Git を用意し、同じ CLI のソースから `uv tool install "git+https://github.com/queria-io/fdl.git@6675c70773b127fea25d984b656881dff3e37c75"` でインストールできます。

## 1. 公開データを使う

空の作業場所から始めます。既定のレジストリからカレンダーを指定します。

```sh
mkdir shop && cd shop
fdl init
fdl install queria/calendar@1.2.1
fdl install --frozen
echo 'SELECT count(*) FROM calendar.calendar.day;' | fdl sql -
```

結果は `26663` 行です。`calendar.calendar.day` は左から依存先の名前、スキーマ名、表名です。`fdl sql -` は標準入力の SQL を実行します。

`datapackage.json` には必要な依存先、`fdl-lock.json` には決定した版が入ります。両方をチームで共有してください。`--frozen` は固定した版を変更せずに検査します。表の中身は問い合わせ時に読みます。

## 2. 自分の CSV を追加する

次の内容を `shop/sales.csv` として保存します。ターミナルの作業場所は引き続き `shop` です。

```csv
date,store,amount
2026-12-01,Shibuya,1200
2026-12-01,Ueno,800
2026-12-02,Shibuya,1500
```

```sh
fdl add sales.csv
```

`main.sales` ができます。`install` は別のパッケージを参照し、`add` は手元の表を作ります。CSV を修正したら `fdl add sales.csv --replace` で取り込み直せます。

## 3. 売上とカレンダーを組み合わせる

以下を `monthly.sql` に保存します。

```sql
SELECT c.year, c.month, sum(s.amount) AS total
FROM main.sales AS s
JOIN calendar.calendar.day AS c ON c.date = s.date
GROUP BY c.year, c.month;
```

```sh
fdl sql monthly.sql
```

| year | month | total |
| --- | --- | --- |
| 2026 | 12 | 3500 |

この集計は表示だけです。次の手順で公開するのは売上の表とカレンダーへの依存情報です。集計結果も表にする方法は [SQL の使い方](/ja/using/sql)を参照してください。

## 4. 最初の版を手元に公開する

```sh
fdl check
fdl host add
export FDL_AUTHOR_NAME=Alice
fdl publish -m "First sales"
fdl log
fdl url 1.0.0
```

`fdl check` は説明と宣言を検査します。この例ではライセンスが未設定という警告が出ます。外部への配布前に[利用条件](/ja/creating/metadata)を記載してください。

`fdl log` に `1.0.0` が表示されます。`fdl url` の URL は配信用の設定です。まだ HTTP サーバーは起動していません。

## 5. 別のプロジェクトで読む（任意）

手元で配布まで試すには、別のターミナルで `shop` に移動し、[Caddy](https://caddyserver.com/) で公開用フォルダだけを配信します。

```sh
caddy file-server --root site --listen 127.0.0.1:8000
```

元のターミナルで新しいプロジェクトを作り、公開した版を `inventory` という名前で使います。

```sh
cd ..
mkdir report && cd report
fdl init
fdl install http://localhost:8000/ --name inventory
fdl install --frozen
```

次を `build.sql` に保存します。合計値を保存できる型に変換し、表を作ります。

```sql
CREATE TABLE totals AS
SELECT sum(amount)::DECIMAL(38,0) AS total FROM inventory.main.sales;
SELECT * FROM totals;
```

```sh
fdl sql build.sql
fdl check
```

`3500` が表示されたら、配信用ターミナルで Ctrl+C を押します。次は[版を更新する](/ja/publishing/versions)か、[公開先を設定する](/ja/publishing/hosts)手順に進めます。
