import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run build` writes into the Python package so the backend serves it.
// `npm run build:demo` produces a static site (GitHub Pages) that reads demo/*.json.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  base: "./",
  build: {
    outDir: mode === "demo" ? "dist-demo" : "../backend/jupyterhub_k8s_dashboard/static",
    emptyOutDir: true,
  },
  define: { __DEMO__: JSON.stringify(mode === "demo") },
  server: { proxy: { "/api": "http://localhost:8000" } },
}));
