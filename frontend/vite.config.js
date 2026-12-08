import { defineConfig } from "vite";

export default defineConfig({
  esbuild: { jsx: "automatic" },
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api/receipts": process.env.RECEIPT_API_TARGET || "http://127.0.0.1:8000",
    },
  },
});
