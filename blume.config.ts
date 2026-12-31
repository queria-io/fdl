import { defineConfig } from "blume";

// Keep both locales in sync when retiring a page.
const redirects = [
  ["/concepts/working-catalogs", "/guides/migrating-from-v1"],
  ["/concepts/working-metadata", "/guides/migrating-from-v1"],
  ["/concepts/compared-with-other-tools", "/concepts/architecture"],
  ["/concepts/datasets", "/concepts/architecture"],
  ["/concepts/versions-and-refs", "/guides/versions"],
  ["/guides/reading-without-duckdb", "/guides/reading"],
  ["/guides/stores", "/guides/publishing"],
  ["/guides/mirrors", "/guides/migrating-from-v1"],
  ["/guides/serving-over-http", "/spec/layout"],
  ["/guides/building-a-host", "/guides/migrating-from-v1"],
  ["/guides/public-and-private", "/guides/authentication"],
  ["/internals/ducklake-formats", "/guides/migrating-from-v1"],
  ["/internals/from-write-to-read", "/concepts/architecture"],
  ["/internals/inside-a-dataset", "/spec/layout"],
  ["/reference/python", "/guides/migrating-from-v1"],
  ["/spec", "/spec/layout"],
  ["/spec/data-files", "/spec/layout"],
  ["/spec/expire-cases", "/guides/versions"],
  ["/spec/gc-cases", "/guides/versions"],
  ["/spec/http", "/spec/layout"],
  ["/spec/reading", "/guides/reading"],
  ["/spec/refs", "/guides/migrating-from-v1"],
  ["/spec/versions", "/spec/layout"],
  ["/spec/writing", "/guides/publishing"],
] as const;

export default defineConfig({
  title: "FDL",
  description:
    "Publish versioned datasets as static files — Data Package 2.0 manifests paired with Apache Iceberg v3 metadata and Parquet data files.",
  logo: "/logo.svg",
  theme: {
    accent: "#673ab7",
  },
  deployment: {
    site: "https://fdl.queria.io",
  },
  content: {
    root: "docs",
  },
  i18n: {
    defaultLocale: "en",
    locales: [
      { code: "en", label: "English" },
      { code: "ja", label: "日本語" },
    ],
  },
  seo: {
    og: {
      fonts: ["Noto Sans JP"],
    },
  },
  redirects: [
    { from: "/cli", to: "/reference/cli" },
    ...redirects.flatMap(([from, to]) => [
      { from, to },
      { from: `/ja${from}`, to: `/ja${to}` },
    ]),
  ],
});
