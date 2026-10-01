import { fileURLToPath, URL } from 'node:url'

import vue from '@vitejs/plugin-vue'
// 必须从 vitest/config 导入：vite 的 defineConfig 不认识下面的 test 字段
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    proxy: {
      // 开发期把 /api 转给后端，避免跨域；生产由 nginx 反代
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
  },
})
