import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` proxies the API to a running `personal-finance-agent serve`
// (default port 8765). `npm run build` writes the app into the Python package
// so `serve` can ship it.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
  build: {
    outDir: "../src/personal_finance_agent/web/static",
    emptyOutDir: true,
    sourcemap: false,
  },
});
