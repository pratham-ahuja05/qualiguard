import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Keep the cache outside node_modules, which is read-only in the container.
  cacheDir: "/tmp/qualiguard-vite",
  server: {
    port: 5173,
    strictPort: true,
    // Same origin for the browser, as the Vercel rewrite will be in production.
    proxy: {
      "/api": {
        target: process.env.API_PROXY_TARGET ?? "http://127.0.0.1:8000",
        // Vite's string shorthand would replace Host, and the API checks Host.
        changeOrigin: false,
      },
    },
  },
});
