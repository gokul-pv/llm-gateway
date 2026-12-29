import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The control API itself serves the finished files, see backend/control/page.py.
export default defineConfig({
  plugins: [react()],
  build: {
    // Files of their own, because our security policy allows nothing inside the page.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
  },
});
