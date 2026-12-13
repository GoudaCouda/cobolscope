import { resolve } from "node:path";
import { defineConfig } from "vitest/config";

export default defineConfig({
  worker: {
    format: "es",
  },
  build: {
    outDir: resolve(__dirname, "../cobolscope/templates/assets"),
    emptyOutDir: false,
    cssCodeSplit: false,
    lib: {
      entry: resolve(__dirname, "src/main.ts"),
      name: "CobolScopePortal",
      formats: ["iife"],
      fileName: () => "portal.bundle.js",
    },
    rollupOptions: {
      output: {
        assetFileNames: (assetInfo) => {
          if (assetInfo.name && assetInfo.name.endsWith(".css")) {
            return "portal.css";
          }
          return "[name][extname]";
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/__tests__/setup.ts"],
    include: ["src/__tests__/**/*.test.ts"],
  },
});
