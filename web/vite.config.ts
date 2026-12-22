import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The backend serves web/dist at "/". Routing is hash based (/#/tema/<id>), so no server fallback is needed.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false, target: "es2022" },
  esbuild: { target: "es2022" },
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://localhost:8000", changeOrigin: false } },
  },
});
