/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// In development, /api/* goes to the orchestrator that Docker Compose publishes on port 8003,
// the same path nginx proxies in the container, so the code never needs the API's address.
const API_TARGET = process.env.API_TARGET ?? "http://localhost:8003";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 3000,
    proxy: {
      "/api": { target: API_TARGET, changeOrigin: true, rewrite: (path) => path.replace(/^\/api/, "") },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],     // the e2e/ folder is Playwright's (npm run e2e)
    coverage: {
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/main.tsx", "src/test/**"],
      reporter: ["text", "html"],
      // `npm run coverage` (and CI) fails below these; Milestone 5 asks for 70% of lines.
      thresholds: { lines: 70, statements: 70 },
    },
  },
});
