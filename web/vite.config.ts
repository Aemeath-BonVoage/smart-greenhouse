import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

const backend = 'http://127.0.0.1:8080'

export default defineConfig({
  base: './',                                       // 使用相对路径，后端与 APP 均可直接使用构建产物
  plugins: [vue()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { '/api': backend, '/ws': { target: backend, ws: true } },
  },
  build: { chunkSizeWarningLimit: 700 },            // 三维库单独打包，进入总览页时加载
  test: { include: ['tests/**/*.test.ts'] },
})
