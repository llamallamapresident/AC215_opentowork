import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    // host: true binds 0.0.0.0 so the dev server is reachable from outside the container.
    host: true,
    port: 5173,
    strictPort: true,
    // The mock (src/mock.js) imports contracts/fixtures/events.json from the repo root,
    // one level above this folder. Vite refuses to serve files outside the project
    // unless the folder is listed here.
    fs: { allow: ['..'] },
  },
  // `npm test` runs Vitest. jsdom gives the tests a browser-like localStorage.
  // `npm run coverage` adds a coverage report (coverage/, gitignored; CI uploads it).
  test: {
    environment: 'jsdom',
    exclude: ['node_modules/**', 'dist/**', 'e2e/**'],
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{js,jsx}'],
      exclude: ['src/**/*.test.{js,jsx}'],
      reporter: ['text-summary', 'json-summary', 'html'],
    },
  },
})
