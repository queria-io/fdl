---
title: Vision
sidebar:
  order: -2
---

Once someone prepares a dataset, others should be able to use it directly in their own analyses and apps.

## Prepare data once and reuse it

When you standardize labels and remove duplicates for an analysis, the resulting table can be valuable to others in its own right.

![One person imports, cleans and checks the source data once. The resulting dataset supports analysis, app development and visualization.](/reuse.svg)

Share the table with its sources and the rules you used to identify duplicates. People who use the same rules can start analyzing it right away. Those who need different rules can see which steps to revisit.

## Make sharing a database as easy as sharing a file

People sharing data should be able to do so without anticipating every question or running a query server. Readers should be free to search and aggregate the data locally with the original table names and column types.

FDL supports both goals by [sharing data as a read-only database](/concepts/standards).

## Share the datasets you create by combining others

Joining data from different sources takes work. You have to figure out which records correspond to one another. The lookup table you create along the way can become a dataset of its own.

![Someone combines datasets A and B into D. Another person combines D with C to create E for analysis and apps.](/compose.svg)

Where the source terms allow, you can also distribute the joined tables with their sources and the steps you took. Someone adding another dataset can reuse the matches you already made.

## Open up data maintenance to everyone

We want anyone who spots an error in public data to be able to propose a correction and share the evidence behind it. People joining the project later should be able to trace what changed and why.

Readers can choose which version to use. They can check an earlier analysis against the original data and compare the results with the corrected version.
