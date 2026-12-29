import { basisPlugins, basisPreset, basisTest } from "@basis/ui/preset";
import { defineConfig } from "vite-plus";

const preset = basisPreset();

export default defineConfig({
  ...preset,
  // The API serves the build from `target/ui/` at the repo's root.
  build: { emptyOutDir: true, outDir: "../target/ui" },
  lint: {
    ...preset.lint,
    overrides: [
      ...(preset.lint.overrides ?? []),
      // Playwright reads its config from the file's default export, as Vite does.
      { files: ["playwright.config.ts"], rules: { "import/no-default-export": "off" } },
      // One browser does one thing after another.
      { files: ["e2e/**"], rules: { "eslint/no-await-in-loop": "off" } },
      // The one file of the browser tests that reads the generated schemas, whose client Node cannot load.
      { files: ["e2e/answers.ts"], rules: { "eslint/no-restricted-imports": "off" } },
    ],
  },
  plugins: basisPlugins(),
  test: await basisTest(),
});
