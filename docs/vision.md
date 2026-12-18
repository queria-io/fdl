---
title: Vision
sidebar:
  order: 0
---

## Use datasets like libraries

When you build a map, you can find a rendering library on npm and add it to your project. What if you could do the same with the population figures and public facilities you want to plot?

Our goal with FDL is to make data prepared by one person easy for someone else to use as part of their software.

## See which data a project depends on

Suppose a map shows the number of libraries per 10,000 residents in each district. A developer taking over the project can trace the figures back to two dependencies.

| Dataset | Version used | Data on the map |
| --- | --- | --- |
| `@city/population` | `1.1.0` | Population by district |
| `@city/libraries` | `2.0.0` | Each library’s location and district code |

When the city updates its population figures, the published map stays the same. The developer can update just the population dataset, check how the figures change in each district and then publish the next map.

## Publish the result for someone else to use

To make the map, the developer [joins the datasets](/guides/join) by district code. The resulting table lists each district’s population, library count and number of libraries per 10,000 residents.

If the source licenses allow it, the developer can [publish the table](/guides/registry) as `@research/library-access`. Column descriptions can explain the reference date and whether the count includes temporarily closed libraries.

A transit researcher can now combine those figures with bus stop locations to study transportation in districts with few libraries. The map developer has already collected the source data and calculated the ratios.

Just as a library on npm can build on other libraries, the output of one data project can become a dependency of the next.
