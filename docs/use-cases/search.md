---
title: Serverless search
---

Publish a product manual’s article list as a static site. Readers can search by category and title in the browser’s SQL editor. Their browsers run the queries, so you don’t need a search server.

## Create the article list

```sh
fdl init manual
cd manual
```

Save the following as `manual/articles.csv`. Replace the sample URLs with your article URLs before publishing.

```csv
title,category,url
Connect a printer,Setup,https://example.org/setup/printer
Connect a scanner,Setup,https://example.org/setup/scanner
Clear a printer jam,Troubleshooting,https://example.org/help/paper-jam
```

[Register the CSV](/guides/csv), build the dataset and start the preview.

```sh
fdl add articles.csv --table main.articles
fdl build
fdl preview
```

## Filter by category and title

Open the displayed URL. In the SQL editor, find setup articles with “printer” in the title.

```sql
SELECT title, url
FROM main.articles
WHERE category = 'Setup' AND lower(title) LIKE '%printer%'
ORDER BY title, url;
```

Only “Connect a printer” matches.

## Publish the static site

Press Ctrl+C in the terminal to stop the preview. Tag the commit you checked and [export the viewer and data](/guides/site).

```sh
fdl tag 1.0.0
fdl export --site --tag 1.0.0
```

The export includes the entire table, even rows the query filtered out. Check that every row and column is public, then serve the contents of `site/` on [GitHub Pages](/integrations/github-pages) or another static host. Run the same SQL on the published site and check that you find the same article.

## When the manual grows

This `LIKE` query uses no search index. It may scan the entire title column even with [HTTP Range](/guides/share) support. Measure the transfer size with the browser cache disabled.

For full-text search in an app, include the article body in the table and configure an index on that column before running [`fdl build`](/reference/profiles). The build includes the configured index in the same commit as the table. Use the table and index from the same release in your app. After deleting an article, check that it disappears from both the table and search results.
