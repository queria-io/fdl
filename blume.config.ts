import { defineConfig } from "blume";

export default defineConfig({
  title: "FDL",
  logo: { text: "❄️ FDL" },
  description: "Build, share and query versioned datasets with FDL",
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
    { from: "/concepts/static-database", to: "/concepts/standards" },
    { from: "/ja/concepts/static-database", to: "/ja/concepts/standards" },
    { from: "/spec/catalog", to: "/spec/registry" },
    { from: "/ja/spec/catalog", to: "/ja/spec/registry" },
    { from: "/guides/dbt", to: "/integrations/dbt" },
    { from: "/ja/guides/dbt", to: "/ja/integrations/dbt" },
    { from: "/concepts/packages", to: "/concepts/datasets" },
    { from: "/ja/concepts/packages", to: "/ja/concepts/datasets" },
    { from: "/guides/queria", to: "/integrations/queria" },
    { from: "/ja/guides/queria", to: "/ja/integrations/queria" },
    { from: "/cli", to: "/reference/cli" },
  ],
});
