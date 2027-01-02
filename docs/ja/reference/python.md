---
title: Python API
description: fdl.connect でプロジェクトを開く方法と、既存の DuckDB 接続に固定した依存先を追加する方法。
---

プログラムを実行する Python 環境に `fdl-cli` をインストールします。CLI 専用の環境にだけインストールした場合、他の Python 環境からは `import fdl` を実行できません。最初のクエリは [Python でパッケージを使う](/ja/using/python)を参照してください。

## fdl.connect

```python
fdl.connect(root: str | pathlib.Path = ".") -> duckdb.DuckDBPyConnection
```

新しいインメモリの DuckDB 接続を開きます。固定した依存先を接続し、書き込み可能な作業用カタログ `lake` を選択します。`lake` の表への変更は接続を閉じた後も残ります。公開は別の操作です。

```python
import fdl

with fdl.connect() as db:
    print(db.execute("SELECT current_database()").fetchone())  # ('lake',)
```

接続を閉じるのは呼び出し側です。`with` 文または `close()` を使います。初期化に失敗した場合は FDL が接続を閉じて例外を返します。

## fdl.attach_inputs

```python
fdl.attach_inputs(db: duckdb.DuckDBPyConnection, root: str | pathlib.Path = ".") -> None
```

渡した接続に検証済みの依存先を追加し、既定のデータベースはそのままにします。作業用カタログは開かず、呼び出し側の接続も閉じません。途中で失敗した場合は、今回追加したカタログだけを切り離そうとします。

```python
import duckdb
import fdl

with duckdb.connect() as db:
    fdl.attach_inputs(db)
    print(db.execute("SHOW DATABASES").fetchall())
```

## 解決方法とエラー

- `root` はソースの `datapackage.json` を含むローカルディレクトリです。相対パスの起点はプロセスの作業ディレクトリです。
- どちらの関数も手元の宣言を確認し、固定した版を配信元と照合します。ロックがない場合や宣言と一致しない場合は、接続前に `fdl install` を実行してください。ファイルだけの依存先も検証しますが、SQL のカタログは作りません。
- 認証不要の表は HTTP(S) の Iceberg REST カタログを接続します。[認証付きの依存先](/ja/publishing/authentication)は、同じ接続で読み取り専用のビューとして参照します。信頼できるプロジェクトと SQL だけを使い、認証の異なる利用者で接続を共有しないでください。
- 依存先の表には `httpfs` と `iceberg`、作業用カタログには `ducklake` を読み込みます。初回は拡張のインストールにネットワーク接続が必要な場合があります。
- SQL では `別名.スキーマ名.表名` と書きます。スキーマ名は公開された表に従い、`main` とは限りません。既存のカタログ名と予約名 `lake`、`memory`、`temp`、`system` は別名に使わないでください。
- プロジェクトや固定版の検証に失敗すると `fdl.errors.FdlError` が発生します。データベースや拡張の例外がそのまま返る場合もあります。SQL のトランザクションは呼び出し側が管理します。
