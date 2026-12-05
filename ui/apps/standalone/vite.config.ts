import react from "@vitejs/plugin-react";
import type { ProxyOptions } from "vite";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: { setupFiles: ["../../test-storage.js"] },
  // Host CSP permits same-origin fonts; keep small KaTeX fonts out of data URLs.
  build: { assetsInlineLimit: 0 },
  server: {
    proxy: Object.fromEntries(["/reader", "/library/topics", "/library/sources", "/library/inbox", "/library/batches"].map(path => [path, {
      target: "http://127.0.0.1:8333", changeOrigin: true,
      configure(proxy) {
        proxy.on("proxyReq", (req, incoming) => {
          const origin = incoming.headers.origin;
          if (origin === "http://localhost:5173" || origin === "http://127.0.0.1:5173") req.setHeader("Origin", "http://127.0.0.1:8333");
        });
      },
    } satisfies ProxyOptions])),
  },
});
