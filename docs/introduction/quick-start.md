---
title: Quick start
description: Join a public calendar to your sales CSV with SQL and publish a first release to a local folder.
---

Use version 1.2.1 of a public calendar to calculate monthly sales. Your first release goes to a folder called `site/` on your computer. You need no account or database configuration.

## Install

Install [uv](https://docs.astral.sh/uv/). The commands below use a shell on macOS, Linux or WSL. Allow internet access for the public package and the first download of extensions.

Use CLI 0.56.0 for this example. Older versions such as 0.55.0 lack the `install` command.

```sh
uv tool install 'fdl-cli==0.56.0'
fdl install --help
```

If 0.56.0 is not yet available on PyPI, install Git and use the same CLI source with `uv tool install "git+https://github.com/queria-io/fdl.git@6675c70773b127fea25d984b656881dff3e37c75"`.

## 1. Use published data

Start in an empty directory. Install the calendar from the default registry.

```sh
mkdir shop && cd shop
fdl init
fdl install queria/calendar@1.2.1
fdl install --frozen
echo 'SELECT count(*) FROM calendar.calendar.day;' | fdl sql -
```

Expect `26663` rows. In `calendar.calendar.day`, the three parts are the dependency alias, schema and table. The dash in `fdl sql -` reads SQL from standard input.

Share both `datapackage.json`, which declares the dependency, and `fdl-lock.json`, which pins the release. The `--frozen` check verifies the pin without changing it. Queries fetch table data on demand.

## 2. Add a CSV file

Save the following as `shop/sales.csv`. Keep your terminal in `shop`.

```csv
date,store,amount
2026-12-01,Shibuya,1200
2026-12-01,Ueno,800
2026-12-02,Shibuya,1500
```

```sh
fdl add sales.csv
```

You now have a table called `main.sales`. Use `install` to reference another package and `add` to create your own table. If you edit the CSV, import it again with `fdl add sales.csv --replace`.

## 3. Join sales to the calendar

Save the following as `monthly.sql`.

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

This query displays the result. The next step publishes the sales table and its calendar dependency declaration. See [SQL](/using/sql) to save query results as another table.

## 4. Publish a release locally

```sh
fdl check
fdl host add
export FDL_AUTHOR_NAME=Alice
fdl publish -m "First sales"
fdl log
fdl url 1.0.0
```

`fdl check` checks descriptions and declarations. Expect a warning about the missing license in this example. [Document the terms of use](/creating/metadata) before distributing the data.

Look for `1.0.0` in the output of `fdl log`. The URLs from `fdl url` show where the release will be served. No HTTP server is running yet.

## 5. Read the result in another project (optional)

To try distribution locally, open a second terminal in `shop`. Serve only the published directory with [Caddy](https://caddyserver.com/).

```sh
caddy file-server --root site --listen 127.0.0.1:8000
```

In the original terminal, create a separate project and install your release under the name `inventory`.

```sh
cd ..
mkdir report && cd report
fdl init
fdl install http://localhost:8000/ --name inventory
fdl install --frozen
```

Save this as `build.sql`. The cast gives the sum a type that can be stored in a table.

```sql
CREATE TABLE totals AS
SELECT sum(amount)::DECIMAL(38,0) AS total FROM inventory.main.sales;
SELECT * FROM totals;
```

```sh
fdl sql build.sql
fdl check
```

Once you see `3500`, press Ctrl+C in the server terminal. Next, [update a release](/publishing/versions) or [configure a host](/publishing/hosts).
