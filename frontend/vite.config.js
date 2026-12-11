import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // 127.0.0.1 em vez de localhost: no Windows o Node pode resolver localhost
      // para ::1 (IPv6), e o uvicorn escuta só em IPv4.
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
