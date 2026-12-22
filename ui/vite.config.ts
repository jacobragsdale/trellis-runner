import { basisPlugins, basisPreset, basisTest } from "@basis/ui/preset";
import { defineConfig } from "vite-plus";

export default defineConfig({
  ...basisPreset(),
  // The API serves the build from `dist/` at the repo's root.
  build: { emptyOutDir: true, outDir: "../dist" },
  plugins: basisPlugins(),
  test: await basisTest(),
});
