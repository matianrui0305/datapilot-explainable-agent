import { build } from 'vite'
import vue from '@vitejs/plugin-vue'

await build({
  configFile: false,
  plugins: [vue()],
  resolve: { preserveSymlinks: true },
  build: process.env.DATAPILOT_FRONTEND_OUT_DIR
    ? { outDir: process.env.DATAPILOT_FRONTEND_OUT_DIR, emptyOutDir: true }
    : undefined,
})
