---
title: Data marketplace
---

A supplier offers a regional price survey. Visitors can try a public sample before buying access to the full survey.

## Separate the sample and the product

Build two independent datasets. Use a small set of approved records for the sample and keep the same column names, types and units as the full survey. Buyers can test their SQL on the sample.

Inspect its tables, statistics, indexes and attachments for restricted content. [Export the sample site](/guides/site) and [publish the sample to a registry](/guides/registry). Anyone who can fetch the site files can read the bundled data, including hidden columns.

## Deliver the full survey

Host the full release separately. The marketplace handles payment and entitlements. The delivery service checks access to the descriptor and every referenced file. Keep credentials out of public metadata and browser assets.

Test both paths. A visitor should only reach the sample. A buyer should receive the purchased version through the authorized delivery channel. Revoking access cannot erase files already downloaded.
