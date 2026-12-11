import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// API_URL permite apontar o proxy para outra porta (usado nos testes de integração).
// 127.0.0.1 em vez de localhost: no Node, "localhost" resolve primeiro para ::1 (IPv6)
// e o uvicorn escuta só em 127.0.0.1.
const API_URL = process.env.API_URL || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': API_URL,
    },
  },
})
