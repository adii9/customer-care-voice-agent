import { resolve } from 'node:path';
import { defineConfig } from 'vite';

// API_PORT must match the server's PORT (default 8000).
const apiPort = process.env.API_PORT ?? '8000';

export default defineConfig({
  server: { port: 5173, strictPort: true, proxy: { '/api': `http://127.0.0.1:${apiPort}` } },
  build: {
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      input: { index: resolve(__dirname, 'index.html'), console: resolve(__dirname, 'console.html') },
    },
  },
});
