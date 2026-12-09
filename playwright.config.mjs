import { defineConfig } from '@playwright/test'

const staging = 'https://sia.dev.neuroboard.app'
const production = 'https://sia.neuroboard.app'
const target = process.env.SIA_QA_TARGET || 'staging'

if (target !== 'staging' && target !== 'production') {
  throw new Error('SIA_QA_TARGET debe ser staging o production')
}

export default defineConfig({
  testDir: './qa',
  outputDir: './qa/artifacts/results',
  reporter: [['list'], ['html', { outputFolder: './qa/artifacts/report', open: 'never' }]],
  workers: 1,
  retries: 0,
  use: { browserName: 'chromium', launchOptions: { args: ['--disable-quic'] } },
  projects: [
    {
      name: 'smoke',
      testMatch: 'smoke.spec.mjs',
      use: {
        baseURL: target === 'production' ? production : staging,
        screenshot: 'only-on-failure',
        trace: 'retain-on-failure',
      },
    },
    {
      name: 'staging',
      testMatch: 'prototipado.spec.mjs',
      use: {
        baseURL: staging,
        trace: 'off',
        screenshot: 'off',
        video: 'off',
      },
    },
  ],
})
