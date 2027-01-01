import { defineConfig } from 'vite'
import { copyFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import react from '@vitejs/plugin-react'
import dvc from 'vite-plugin-dvc'


// Public base URL the DVC cache is served from. Unset → the plugin derives it
// from the DVC remote (currently AWS S3). Set to the R2 custom-domain cache
// root (e.g. `https://data.jct.rbw.sh/.dvc/cache`) to cut prod over to R2.
const dvcBaseUrl = process.env.VITE_DVC_BASE_URL || undefined

// GH Pages doesn't natively serve SPA routes — visiting /map directly would
// 404 without a fallback. Emit a copy of index.html as 404.html so any
// unknown path serves the SPA, which then routes client-side.
function ghPagesSpaFallback() {
  return {
    name: 'gh-pages-spa-fallback',
    apply: 'build' as const,
    async closeBundle() {
      const dist = resolve(__dirname, 'dist')
      await copyFile(resolve(dist, 'index.html'), resolve(dist, '404.html'))
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), dvc({ root: 'public', baseUrl: dvcBaseUrl }), ghPagesSpaFallback()],

  // deck.gl + maplibre are large; left to lazy discovery, Vite pre-bundles them
  // during the first cold page load and then forces a client reload when it
  // finishes ("optimized dependencies changed. reloading"). That reload can race
  // the in-flight geojson fetch, so the first visit sometimes hangs on the
  // loading spinner while a refresh (deps already bundled) loads instantly.
  // Pre-declaring them bundles everything at server start, before the first load.
  optimizeDeps: {
    include: ['@deck.gl/core', '@deck.gl/layers', '@deck.gl/react', 'react-map-gl/maplibre', 'maplibre-gl'],
  },

  server: {
    port: 3201,  // JC area code
    host: true,
    allowedHosts: true,  // trusted-tailnet dev server, reached by bare MagicDNS name (e.g. `m3:3201`)
    // App-data API (`/api/*`) and DVC data (`/d/*`) live in the `jct-edge` Worker; point at
    // a local `wrangler dev` (`VITE_API_ORIGIN=http://localhost:3205`) to test edge changes.
    // `VITE_DVC_BASE_URL=/d` keeps data same-origin, so any host (e.g. `m3:3201` from a
    // phone) works; the R2 bucket's CORS only allows localhost and jct.rbw.sh.
    proxy: {
      '/api': { target: process.env.VITE_API_ORIGIN || 'https://jct.rbw.sh', changeOrigin: true },
      '/d/': { target: process.env.VITE_API_ORIGIN || 'https://jct.rbw.sh', changeOrigin: true },
    },
  },

  preview: {
    port: 3201,
  }
})
