import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",            // not reachable from the network
    port: 5173,
    strictPort: true,
    // Same-origin in development: the browser calls /api on :5173 and Vite forwards it, so no CORS is needed.
    proxy: { "/api": "http://127.0.0.1:3000" },
  },
  preview: { host: "127.0.0.1" },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.tsx"],
  },
});
