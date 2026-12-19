---
title: Join datasets
---

Use a second dataset to look up each town’s postal code and total deliveries by postal code. Start where [the dependency guide](/guides/dependencies) left off, with the town directory `geo` back at version `1.0.0`.

## Prepare the delivery counts

Move up one directory from `report/` and create a dataset called `deliveries`. East has 4 deliveries and West has 7.

```sh
cd ..
fdl init deliveries
cd deliveries
printf 'town,items\nEast,4\nWest,7\n' > totals.csv
fdl add totals.csv --table main.totals --type items=integer
fdl build
fdl tag 1.0.0
fdl publish ../releases/deliveries --tag 1.0.0
```

## Total deliveries by postal code

Return to `report/` and add the delivery counts under the alias `orders`.

```sh
cd ../report
fdl install ../releases/deliveries/versions/1.0.0/datapackage.json --as orders
fdl preview
```

The deliveries table contains only town names and counts. Join the tables on their shared column, `town`, then group the counts by `postal_code` from `geo`. Each town name maps to one postal code in this example.

Open the printed URL in a browser and run this query in the SQL editor.

```sql
SELECT p.postal_code, SUM(d.items) AS items
FROM geo.main.places AS p
JOIN orders.main.totals AS d ON p.town = d.town
GROUP BY p.postal_code
ORDER BY p.postal_code;
```

In version `1.0.0` of `geo`, East and West share a postal code, so the query returns one row.

| postal_code | items |
| --- | ---: |
| `0012345` | 11 |

## Update only the postal codes and rerun the query

Press Ctrl+C in the terminal to stop the preview. Since you installed `geo` from a local path, use `--from` to select the corrected release’s `datapackage.json`. This leaves `orders` unchanged.

```sh
fdl update geo --from ../releases/places/versions/1.0.1/datapackage.json
fdl preview
```

Run the same SQL again. Version `1.0.1` changes the postal code for West to `0012346`, so the query now returns two rows.

| postal_code | items |
| --- | ---: |
| `0012345` | 4 |
| `0012346` | 7 |

Press Ctrl+C in the terminal to stop the preview when you finish.
