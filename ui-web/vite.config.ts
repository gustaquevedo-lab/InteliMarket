import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['favicon.svg', 'robots.txt', 'apple-touch-icon.png', 'pwa-192x192.png', 'pwa-512x512.png', 'deposito-icon.svg'],
      manifest: {
        id: '/',
        name: 'InteliMarket — Extra Supermercado',
        short_name: 'InteliMarket',
        description: 'Sistema integral de gestión, operaciones, inventario, tesorería y supervisión — Extra Supermercado.',
        theme_color: '#0F172A',
        background_color: '#020617',
        display: 'standalone',
        orientation: 'any',
        scope: '/',
        start_url: '/',
        categories: ['business', 'finance', 'productivity'],
        lang: 'es',
        icons: [
          {
            src: 'pwa-192x192.png',
            sizes: '192x192',
            type: 'image/png',
          },
          {
            src: 'pwa-512x512.png',
            sizes: '512x512',
            type: 'image/png',
          },
          {
            src: 'pwa-maskable-512x512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'maskable',
          },
          {
            src: 'deposito-icon.svg',
            sizes: '512x512',
            type: 'image/svg+xml',
            purpose: 'any',
          },
        ],
        shortcuts: [
          {
            name: 'Dashboard',
            short_name: 'Inicio',
            description: 'Panel principal del sistema',
            url: '/',
            icons: [{ src: 'pwa-192x192.png', sizes: '192x192' }],
          },
          {
            name: 'Recepción en Muelle',
            short_name: 'Muelle',
            description: 'Descarga de mercaderías con lotes y vencimiento',
            url: '/deposito',
            icons: [{ src: 'deposito-icon.svg', sizes: '512x512' }],
          },
          {
            name: 'Radar de Supervisor',
            short_name: 'Supervisor',
            description: 'Monitoreo de cajas y autorizaciones en piso',
            url: '/supervisor',
            icons: [{ src: 'supervisor-icon-192.png', sizes: '192x192' }],
          },
          {
            name: 'Facturación',
            short_name: 'Ventas',
            description: 'Historial de facturas y comprobantes',
            url: '/sales',
            icons: [{ src: 'pwa-192x192.png', sizes: '192x192' }],
          },
        ],
        screenshots: [],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,ico,png,svg,woff2}'],
        globIgnores: ['**/auditoria/**', '**/auditoria-stock/**', '**/*.json'],
        navigateFallbackDenylist: [/^\/auditoria/, /^\/auditoria-stock/, /^\/api/],
        maximumFileSizeToCacheInBytes: 6 * 1024 * 1024,
        navigateFallback: '/index.html',
        cleanupOutdatedCaches: true,
        skipWaiting: true,
        clientsClaim: true,
        runtimeCaching: [
          {
            // Órdenes de compra y recepciones siempre en vivo: evita mostrar OCs anuladas o perder OCs recién autorizadas
            urlPattern: ({ url }) =>
              url.origin === self.location.origin &&
              (url.pathname.includes('/purchase-orders') || url.pathname.includes('/purchase-receipts')),
            handler: 'NetworkOnly',
            method: 'GET',
          },
          {
            urlPattern: ({ url }) => url.pathname.startsWith('/api/') && url.origin === self.location.origin,
            handler: 'NetworkFirst',
            method: 'GET',
            options: {
              cacheName: 'intelimarket-api',
              expiration: { maxEntries: 120, maxAgeSeconds: 60 * 60 * 6 },
              networkTimeoutSeconds: 8,
              cacheableResponse: { statuses: [0, 200] },
            },
          },
          {
            urlPattern: /\.(png|svg|jpg|jpeg|webp|gif|woff2?)$/i,
            handler: 'CacheFirst',
            options: {
              cacheName: 'intelimarket-assets',
              expiration: { maxEntries: 200, maxAgeSeconds: 60 * 60 * 24 * 30 },
              cacheableResponse: { statuses: [0, 200] },
            },
          },
        ],
      },
      devOptions: {
        enabled: false,
      },
    }),
  ],
  server: {
    port: 5173,
    host: true,
    allowedHosts: true,
    watch: {
      usePolling: true,
    },
    proxy: {
      '/api': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/uploads': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/download': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/static': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  preview: {
    port: 4173,
    host: true,
    allowedHosts: true,
    proxy: {
      '/api': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/uploads': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/download': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/static': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: '../ui-web-dist',
    emptyOutDir: true,
  },
})
