import { chromium, loginStaging, stagingEmails } from './sia-test-browser.mjs'

const role = process.argv[2]
const open = process.argv[3] === '--open'
if (!Object.hasOwn(stagingEmails, role)) {
  console.error('Seleccioná Coordinadora, Gestor o Emprendedor.')
  process.exit(2)
}

const browser = await chromium.launch({ headless: !open })
try {
  const { page } = await loginStaging(browser, role)
  console.log(`SIA staging · HTTP 200 · ${role}`)
  if (open) {
    await page.goto('/')
    if (!page.isClosed()) await page.waitForEvent('close', { timeout: 0 })
  }
} finally {
  await browser.close()
}
