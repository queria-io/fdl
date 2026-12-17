---
title: Serverless search
---

Let readers search a product manual in their browsers. The static host serves the viewer and files. It runs no search process.

## Start with title search

Create a `main.articles` table with one row per article and columns for its title, category and URL. Run this query in [the preview](/guides/site) to find setup articles about printers.

```sql
SELECT title, url
FROM main.articles
WHERE category = 'Setup' AND lower(title) LIKE '%printer%'
ORDER BY title, url
```

Export the site and repeat the query with the preview stopped. Check that each link opens the matching article.

## When the manual grows

A substring match can scan the entire title column. Measure the bytes transferred with the browser cache disabled. [HTTP Range](/guides/share) allows partial downloads but does not guarantee a selective scan.

Full-text search requires a compatible index built for the same release. After removing an article, verify that the new release excludes it from both the table and search results.
