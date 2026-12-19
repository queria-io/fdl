---
title: Why FDL?
sidebar:
  order: -3
---

Why do people working with the same data keep doing the same preparation work?

## It takes time to get data ready

Before you can run your first calculation, you may need to read several file formats, standardize labels and remove duplicate records.

What counts as a duplicate? How should you treat rows with missing values? Answering these questions can mean digging through source documents or contacting the people who collected the data.

## Prepared data rarely travels with the results

A report often includes a chart and a link to the source. The table behind the chart tends to stay on the analyst’s computer.

![Three people independently import, clean and check the same source data for analysis, app development and visualization.](/preparation.svg)

Anyone who wants to explore a different question has to follow the link and prepare the data all over again. So does anyone building an app.

## Sharing data is hard

Why not share the prepared tables? Even when the tables are ready, it takes work to let someone else query them freely in their own environment.

| Method | Work for the provider | Work for the recipient |
| --- | --- | --- |
| Files | Choose a format and export each update | Import files and specify column types |
| API | Decide which fields and filters to support and run the service | Write code to retrieve data from each API |
| Database connection | Manage permissions and server load | Set up a connection and request access |

## It can be hard to tell which data you used

Once someone corrects the data, repeating the same calculation can give a different result from the one in a report.

If the source link now points to updated data and the original is gone, you can’t tell which corrections affected the result. This can happen even when you revisit your own report.

We built FDL so people could share the data they prepared exactly as they used it.
