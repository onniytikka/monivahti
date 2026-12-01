import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// `npm run dev` serves the dashboard with hot reload on :5173 and passes /api on to the Python
// server (python -m monivahti serve, on :8000). `npm run build` writes dist/, which that
// server serves itself, so in production there is one process and no cross-origin requests.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
})
