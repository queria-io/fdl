import { defineConfig } from "blume";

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
    { from: "/concepts/working-catalogs", to: "/guides/migrating-from-v1" },
    { from: "/concepts/working-metadata", to: "/guides/migrating-from-v1" },
    { from: "/concepts/compared-with-other-tools", to: "/concepts/architecture" },
    { from: "/guides/reading-without-duckdb", to: "/guides/reading" },
    { from: "/ja/concepts/working-catalogs", to: "/ja/guides/migrating-from-v1" },
    { from: "/ja/concepts/working-metadata", to: "/ja/guides/migrating-from-v1" },
    { from: "/ja/concepts/compared-with-other-tools", to: "/ja/concepts/architecture" },
    { from: "/ja/guides/reading-without-duckdb", to: "/ja/guides/reading" },
  ],
});
