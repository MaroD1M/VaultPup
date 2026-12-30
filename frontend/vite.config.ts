import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    vue(),
    VitePWA({
      registerType: "prompt",
      injectRegister: "auto",
      includeAssets: [
        "favicon.svg",
        "favicon-16.png",
        "favicon-32.png",
        "apple-touch-icon.png",
      ],
      manifest: {
        name: "VaultPup",
        short_name: "VaultPup",
        description: "VaultPup — 自托管 Telegram 本地归档 / Self-hosted Telegram archive",
        lang: "zh-CN",
        start_url: "/",
        scope: "/",
        display: "standalone",
        background_color: "#0c0e12",
        theme_color: "#0c0e12",
        icons: [
          { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
          { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
      workbox: {
        navigateFallback: "/index.html",
        navigateFallbackDenylist: [
          /^\/api\//,
          /^\/media\//,
          /^\/healthz/,
          /^\/ws/,
          /^\/legal\//,
          /^\/docs\//,
        ],
        cleanupOutdatedCaches: true,
        globPatterns: ["**/*.{js,css,html,svg,png,webp,wasm,txt,md}"],
        runtimeCaching: [
          {
            urlPattern: /^https?:\/\/[^/]+\/api\//,
            handler: "NetworkOnly",
          },
          {
            urlPattern: /^https?:\/\/[^/]+\/media\//,
            handler: "NetworkOnly",
          },
          {
            urlPattern: /\.woff2(?:\?.*)?$/,
            handler: "CacheFirst",
            options: {
              cacheName: "vaultpup-fonts",
              expiration: { maxEntries: 150, maxAgeSeconds: 365 * 24 * 3600 },
            },
          },
        ],
      },
    }),
  ],
  build: { outDir: "dist", emptyOutDir: true },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8080",
      "/healthz": "http://127.0.0.1:8080",
      "/media": "http://127.0.0.1:8080",
    },
  },
});
