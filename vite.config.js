import { defineConfig } from 'vite'
import { localAdminPlugin } from './scripts/local-admin.js'
import { nowApiPlugin } from './scripts/now-api-dev.js'
import { clockDevPlugin } from './scripts/clock-dev.js'
import { GPS_CLOCK_ENABLED } from './lib/clock.js'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'
import { templateCompilerOptions } from '@tresjs/core'

const galleryProxy = {
  target: 'https://media.leodeng.dev',
  changeOrigin: true,
  rewrite: path => path.replace(/^\/gallery-media\/([^/]+)\//, '/photos/$1/originals/'),
}

const audioProxy = {
  target: 'https://media.leodeng.dev',
  changeOrigin: true,
  rewrite: path => path.replace(/^\/api\/terminal-audio\//, '/voice/'),
}

const clockProxy = GPS_CLOCK_ENABLED ? { '/api/time': { target: 'https://leodeng.dev', changeOrigin: true } } : {}

export default defineConfig(async ({ isSsrBuild, command }) => {
  // Load preview tooling only at dev-server startup. A static import would
  // make Vite's config bundler resolve the CLI's not-yet-built SSR artifact.
  const previewPlugins = command === 'serve'
    ? [(await import(new URL('./scripts/legacy-dev.js', import.meta.url).href)).legacyPreviewPlugin()]
    : []
  return {
    plugins: [...(GPS_CLOCK_ENABLED ? [clockDevPlugin()] : []), nowApiPlugin(), ...previewPlugins, localAdminPlugin(), vue({ ...templateCompilerOptions }), tailwindcss()],
    server: {
      // Plain Vite does not run Pages Functions. Proxy the public, read-only
      // endpoints so the clock and now-playing data can be previewed locally.
      proxy: {
        '/gallery-media': galleryProxy,
        '/api/terminal-audio': audioProxy,
        ...clockProxy,
        '/api/now-playing': {
          target: 'https://leodeng.dev',
          changeOrigin: true,
        },
      },
    },
    preview: { proxy: { ...clockProxy, '/api/terminal-audio': audioProxy, '/gallery-media': galleryProxy } },
    build: {
      rollupOptions: {
        output: isSsrBuild ? {} : {
          manualChunks: {
            'highlight': ['highlight.js/lib/common'],
            'marked': ['marked'],
          }
        }
      }
    }
  }
})
