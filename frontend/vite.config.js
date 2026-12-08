import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    // PWA: TemanTahfidz bisa di-"Install" dari Chrome (laptop & HP) dan terbuka seperti aplikasi.
    // Service worker hanya menyimpan tampilan aplikasi (HTML/JS/CSS/ikon); data & AI tetap lewat internet.
    VitePWA({
      registerType: 'autoUpdate', // versi baru langsung dipakai saat aplikasi dibuka lagi
      injectRegister: false, // didaftarkan sendiri di main.jsx
      includeAssets: ['quran.png', 'apple-touch-icon.png'],
      manifest: {
        id: '/',
        name: 'TemanTahfidz',
        short_name: 'TemanTahfidz',
        description: 'Teman menghafal Al-Quran: cek hafalan dengan AI, progres, Al-Quran digital, hadits, dan jadwal sholat.',
        lang: 'id',
        start_url: '/dashboard',
        scope: '/',
        display: 'standalone',
        background_color: '#020617',
        theme_color: '#020617',
        categories: ['education', 'lifestyle'],
        icons: [
          { src: '/pwa-192x192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
          { src: '/pwa-512x512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
          { src: '/maskable-512x512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,png,svg,ico,woff2}'],
        navigateFallback: '/index.html',
        // Alamat milik backend, bukan halaman React: jangan dijawab dengan index.html
        navigateFallbackDenylist: [/^\/api\//, /^\/docs/, /^\/redoc/, /^\/openapi\.json/, /^\/\.well-known\//],
        cleanupOutdatedCaches: true,
      },
    }),
  ],
})
