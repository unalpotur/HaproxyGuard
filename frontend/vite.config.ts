import { defineConfig, loadEnv } from 'vite'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, fileURLToPath(new URL('..', import.meta.url)), 'HG_'), ...process.env }
  const port = Number(env.HG_FRONTEND_PORT ?? 5173)
  return {
    plugins: [react()],
    server: {
      port,
      strictPort: true,
      proxy: {
        '/api': {
          target: env.HG_API_URL ?? `http://127.0.0.1:${env.HG_API_PORT ?? 8000}`,
          ws: true,
        },
      },
    },
    preview: { port, strictPort: true },
  }
})
