import { defineConfig } from "blume";

// Keep both locales in sync when retiring a page.
const redirects = [
  ["/getting-started", "/introduction/quick-start"],
  ["/concepts/architecture", "/spec/architecture"],
  ["/tutorials/census", "/creating/census"],
  ["/guides/reading", "/using/sql"],
  ["/guides/upstreams", "/using/install"],
  ["/guides/publishing", "/publishing/hosts"],
  ["/guides/geometry-and-assets", "/creating/resources"],
  ["/guides/dbt", "/creating/ducklake"],
  ["/guides/metadata", "/creating/metadata"],
  ["/guides/versions", "/publishing/versions"],
  ["/guides/authentication", "/publishing/authentication"],
  ["/guides/github-pages", "/publishing/github-pages"],
  ["/guides/migrating-release-history", "/publishing/migrating-release-history"],
  ["/guides/migrating-from-v1", "/publishing/migrating-from-v1"],
  ["/concepts/working-catalogs", "/publishing/migrating-from-v1"],
  ["/concepts/working-metadata", "/publishing/migrating-from-v1"],
  ["/concepts/compared-with-other-tools", "/spec/architecture"],
  ["/concepts/datasets", "/spec/architecture"],
  ["/concepts/versions-and-refs", "/publishing/versions"],
  ["/guides/reading-without-duckdb", "/using/sql"],
  ["/guides/stores", "/publishing/hosts"],
  ["/guides/mirrors", "/publishing/migrating-from-v1"],
  ["/guides/serving-over-http", "/spec/layout"],
  ["/guides/building-a-host", "/publishing/migrating-from-v1"],
  ["/guides/public-and-private", "/publishing/authentication"],
  ["/internals/ducklake-formats", "/publishing/migrating-from-v1"],
  ["/internals/from-write-to-read", "/spec/architecture"],
  ["/internals/inside-a-dataset", "/spec/layout"],
  ["/spec", "/spec/layout"],
  ["/spec/data-files", "/spec/layout"],
  ["/spec/expire-cases", "/publishing/versions"],
  ["/spec/gc-cases", "/publishing/versions"],
  ["/spec/http", "/spec/layout"],
  ["/spec/reading", "/using/sql"],
  ["/spec/refs", "/publishing/migrating-from-v1"],
  ["/spec/versions", "/spec/layout"],
  ["/spec/writing", "/publishing/hosts"],
] as const;

export default defineConfig({
  title: "FDL",
  description:
    "Install versioned data packages, query them with SQL, and publish your own tables and files.",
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
