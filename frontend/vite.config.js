import path from "node:path";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import frappeui from "frappe-ui/vite";

// The console is served by Frappe at /crema (crema/www/crema.html), with its
// assets under /assets/crema/frontend/. `yarn dev` serves it on Vite's own
// port and proxies /api, /app, /assets and /login to the bench.
export default defineConfig({
  plugins: [
    frappeui({
      // Under Frappe Manager the site is served on port 80: run
      // `FRAPPE_WEB_SERVER_PORT=80 yarn dev` and open http://<site>:8080/crema.
      frappeProxy: { port: 8080 },
      // The boot script lives in index.html itself (window.crema_boot).
      jinjaBootData: false,
      // frappe-ui 1.0.0-beta.24 imports ~icons/lucide/* itself, so its icon plugin stays on (as in Helpdesk).
      // It writes auto-imports.d.ts and components.d.ts, which are gitignored.
      lucideIcons: true,
      buildConfig: {
        outDir: "../crema/public/frontend",
        baseUrl: "/assets/crema/frontend/",
        indexHtmlPath: "../crema/www/crema.html",
        emptyOutDir: true,
        sourcemap: false,
      },
    }),
    vue(),
  ],
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "src"),
    },
    dedupe: ["vue", "vue-router", "frappe-ui"],
  },
});
