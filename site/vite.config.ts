import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Relative base + build into ../docs so GitHub Pages can serve the site
// straight from the `docs/` folder of the default branch.
export default defineConfig({
  plugins: [react()],
  base: './',
  build: {
    outDir: '../docs',
    emptyOutDir: true,
  },
})
