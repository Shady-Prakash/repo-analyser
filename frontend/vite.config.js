import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The FastAPI server serves the build from /static/app/. `npm run dev` proxies the API to it.
export default defineConfig(({ command }) => ({
  plugins: [react()],
  base: command === "build" ? "/static/app/" : "/",
  build: {
    outDir: "../static/app",
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      output: {
        // React changes far less often than the app, so browsers keep it cached across deploys.
        manualChunks: (id) => (/node_modules\/(react|react-dom|scheduler)\//.test(id) ? "react" : undefined),
      },
    },
  },
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000", "/auth": "http://127.0.0.1:8000" },
  },
  test: { environment: "node" },
}));
