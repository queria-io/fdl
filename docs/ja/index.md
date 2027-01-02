---
title: FDL
description: 公開データをプロジェクトに取り込み、SQL で利用し、自分のデータをバージョン付きで配布します。
sidebar:
  label: FDL とは
---

FDL はデータのパッケージマネージャーです。表やファイルをまとめて一つの版として配布し、使う側は必要な版を選んでプロジェクトに固定できます。

たとえば、売上の集計に公開カレンダーを使うとします。FDL でカレンダーの版を固定しておけば、来月カレンダーが更新されても、同じ入力で集計をやり直せます。

[クイックスタート](/ja/introduction/quick-start)では、公開カレンダーをインストールし、売上 CSV と組み合わせ、手元のフォルダに最初の版を作ります。

## 目的から選ぶ

| やりたいこと | 読むページ |
| --- | --- |
| データを探している人に固定版を渡す | [パッケージとバージョン](/ja/introduction/why) |
| 既存のデータを使う | [インストールと更新](/ja/using/install) · [SQL](/ja/using/sql) · [Python](/ja/using/python) · [JavaScript](/ja/using/javascript) |
| 自分のデータをまとめる | [ファイルの取り込み](/ja/creating/import) · [説明を書く](/ja/creating/metadata) · [ファイルを同梱する](/ja/creating/resources) |
| チームや社外に配る | [公開先](/ja/publishing/hosts) · [レジストリ](/ja/publishing/registries) · [非公開データ](/ja/publishing/authentication) |
| 既存の履歴を引き継ぐ | [公開先に応じた移行手順](/ja/publishing/migrating-release-history) |
| ツールを実装する | [パッケージ仕様](/ja/spec/package) · [読み取りの仕組み](/ja/spec/architecture) · [CLI](/ja/reference/cli) |
