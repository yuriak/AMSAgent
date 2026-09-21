import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../src/amsagent/resources/web", emptyOutDir: true },
  server: {
    proxy: {
      "/management": "http://127.0.0.1:8000",
      "/operations": "http://127.0.0.1:8000",
      "/cases": "http://127.0.0.1:8000",
      "/analyses": "http://127.0.0.1:8000",
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    include: ["src/**/*.test.tsx"],
  },
});
