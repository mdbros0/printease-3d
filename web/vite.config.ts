/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: "prompt",
      strategies: "injectManifest",
      srcDir: "src",
      filename: "sw.ts",
      injectManifest: { globPatterns: ["**/*.{js,css,html,svg,png}"] },
      manifest: {
        name: "PrintEase 3D",
        short_name: "PrintEase",
        description: "Control the Centauri Carbon 2",
        theme_color: "#0e0e10",
        background_color: "#0e0e10",
        display: "standalone",
        start_url: "/",
        share_target: {
          action: "/share-target", method: "POST", enctype: "multipart/form-data",
          params: { files: [{ name: "files", accept: [".stl", ".3mf", ".zip", "model/stl", "model/3mf", "application/zip", "application/sla", "application/octet-stream"] }] },
        },
        icons: [
          { src: "icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "icon-512.png", sizes: "512x512", type: "image/png" },
          { src: "icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
    }),
  ],
  build: { outDir: "../src/printhub/static", emptyOutDir: true },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8484",
      "/ws": { target: "ws://127.0.0.1:8484", ws: true },
    },
  },
  test: { environment: "jsdom", setupFiles: ["src/test-setup.ts"], globals: true },
});
