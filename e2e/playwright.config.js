// System tests against the throwaway e2e stack (compose.e2e.yml, `npm run stack:up`): the
// API on API_URL and the website on FRONTEND_URL, in Chromium. global-setup.js refuses any
// other stack (stack.js). See docs/testing.md; CI runs them in e2e.yml.
import { defineConfig, devices } from '@playwright/test'

import { API_URL, FRONTEND_URL } from './stack.js'

export { API_URL, FRONTEND_URL }

export default defineConfig({
  testDir: './tests',
  globalSetup: './global-setup.js',
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list'], ['html', { open: 'never' }], ['junit', { outputFile: 'test-results/junit.xml' }]],
  use: {
    baseURL: FRONTEND_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // PW_CHANNEL=chrome uses the installed Google Chrome instead of Playwright's Chromium.
    channel: process.env.PW_CHANNEL || undefined,
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 860 } } },
    { name: 'phone', use: { ...devices['Pixel 7'] }, testMatch: /user-flows|onboarding/ },
  ],
})
