import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  resolve: { preserveSymlinks: true },
  optimizeDeps: { esbuildOptions: { preserveSymlinks: true } },
  server: {
    proxy: {
      '/api': { target: process.env.VITE_BACKEND_TARGET || 'http://127.0.0.1:8000', changeOrigin: true },
      '/health': { target: process.env.VITE_BACKEND_TARGET || 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
})
