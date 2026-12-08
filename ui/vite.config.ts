import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/** Đường dẫn API được chuyển tiếp tới FastAPI khi chạy `pnpm dev`. */
const API_PREFIXES = [
  "/health",
  "/manifest",
  "/jds",
  "/cvs",
  "/assignments",
  "/assignment-batches",
  "/processes",
  "/tasks",
  "/ops",
  "/events",
  "/demo",
];

/** Cấu hình Vite: build tĩnh vào `dist/`, FastAPI phục vụ ở `/`. */
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: Object.fromEntries(API_PREFIXES.map((prefix) => [prefix, "http://127.0.0.1:8000"])),
  },
  build: { outDir: "dist", chunkSizeWarningLimit: 2000 },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
