import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The landing page. `badstate site` writes its data, and adds a demo next to it.
export default defineConfig({
  plugins: [react()],
  root: "site",
  base: "./",
  build: { outDir: "../dist-site", emptyOutDir: true },
});
