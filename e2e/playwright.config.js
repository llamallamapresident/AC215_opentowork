// System tests against a running stack (docker compose up): the API on API_URL and the
// website on FRONTEND_URL, in Chromium. See docs/testing.md; CI runs them in e2e.yml.
import { defineConfig, devices } from '@playwright/test'

export const FRONTEND_URL = process.env.FRONTEND_URL ?? 'http://localhost:5173'
export const API_URL = process.env.API_URL ?? 'http://localhost:8000'

export default defineConfig({
  testDir: './tests',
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
