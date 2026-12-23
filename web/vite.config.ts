import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  build: { outDir: "dist", sourcemap: false },
  server: { proxy: Object.fromEntries(["/api", "/estado", "/flujo"].map((r) => [r, "http://127.0.0.1:8790"])) },
  test: { environment: "node", css: true, include: ["src/**/*.test.ts"] },
});
