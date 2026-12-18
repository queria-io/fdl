---
title: Static Database
---

A static database separates data delivery from query execution by combining three components.

1. Open data formats store the data. For example, Parquet files hold rows, and Iceberg or DuckLake can organize multiple files into a single table.
2. Object storage serves the files over HTTP. Examples include Amazon S3 and Cloudflare R2.
3. Embedded query engines read the files directly and run queries on the reader’s device. Examples include DuckDB in an application and Icebird in the FDL catalog.

Once the files are available, readers can explore them without asking the publisher to add an API for each new calculation. The publisher can serve the files without running a database server to process everyone’s queries.

## How people use static databases

With [open data](/use-cases/open-data), readers can group records by region or year in their browsers. With [serverless search](/use-cases/search), a web page can read the files directly and filter rows as readers change their criteria.

## Where FDL fits

FDL is one tool for building and distributing static databases. Run `fdl build` to turn CSV files or SQL models into a [dataset with Iceberg tables](/concepts/storage). Tag the commit with `fdl tag 1.0.0`, then use `fdl export --site` to include a [browser viewer](/guides/site).

See [FDL Architecture](/concepts/standards) for the file formats and how readers open a table.

Visit [staticdatabase.org](https://staticdatabase.org/) for examples built without FDL and an explanation of what makes this architecture practical today.
