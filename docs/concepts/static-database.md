---
title: Static Database
---

A static database stores a fixed set of tables in files. Readers run queries on their own devices. You can distribute the files through a shared folder or serve them over HTTP. The web host never needs to execute SQL.

## What stays fixed?

In the [coffee shop example](/getting-started), every reader opens the same sales figures. One reader can rank drinks by revenue while another ranks them by cups sold. Neither query changes the underlying data.

A correction to an order calls for a [new release](/concepts/versioning). This works well for reports and public datasets. A checkout system that needs to reserve stock as orders arrive still needs a service that can coordinate writes.

## What FDL adds

You can build a static database with any tool that produces queryable files. FDL gives tables stable names, bundles them as a [package](/concepts/packages) and tracks which version a project uses. You can also [export a browser viewer](/guides/site) alongside the data.
