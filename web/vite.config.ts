import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The Python package serves the build. Relative paths let an export work in any directory.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "../src/badstate/static", emptyOutDir: true },
  server: { proxy: { "/data": "http://127.0.0.1:8642", "/api": "http://127.0.0.1:8642" } },
});
