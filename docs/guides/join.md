---
title: Join datasets
---

Start in `report/` with `geo` pinned to `1.0.0` at the end of [the dependency guide](/guides/dependencies). A second dataset records deliveries by town.

```sh
cd ..
fdl init deliveries
cd deliveries
printf 'town,items\nEast,4\nWest,7\n' > totals.csv
fdl add totals.csv --table main.totals --type items=integer
fdl build
fdl tag 1.0.0
fdl publish ../releases/deliveries --tag 1.0.0
cd ../report
fdl install ../releases/deliveries/versions/1.0.0/datapackage.json --as orders
fdl preview
```

Each alias selects a dataset. Join on the town name, which is unique in this example. Joining on a shared postal code would count some deliveries twice.

Open the printed URL and run this query in the SQL editor. Stop the preview with Ctrl+C in the terminal when you finish.

```sql
SELECT p.postal_code, sum(d.items) AS items
FROM geo.main.places AS p
JOIN orders.main.totals AS d ON p.town = d.town
GROUP BY p.postal_code ORDER BY p.postal_code;
```

The result is one row, `0012345` with 11 items. Update only `geo` to `1.0.1`, restart `fdl preview` and repeat the query. The totals split into 4 for `0012345` and 7 for `0012346`. The selected deliveries stay the same.
