import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  build: { target: "es2023" },
  // For `npm run dev`, with `afterlife demo` running alongside.
  // The opening page comes from there too, because only its build is a page to keep.
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8400", "/open-locked-file.html": "http://127.0.0.1:8400" } },
  test: { include: ["src/**/*.test.ts"] },
});
