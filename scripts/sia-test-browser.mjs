import { createRequire } from 'node:module'
import { homedir } from 'node:os'
import { join } from 'node:path'

const require = createRequire(join(process.env.SIA_QA_DIR ?? join(homedir(), '.local/share/sia-qa'), 'package.json'))
export const { chromium } = require('@playwright/test')
export const staging = 'https://sia.dev.neuroboard.app'
export const stagingEmails = {
  Coordinadora: 'SIA_TEST_COORDINATOR_EMAIL',
  Gestor: 'SIA_TEST_MANAGER_EMAIL',
  Emprendedor: 'SIA_TEST_ENTREPRENEUR_EMAIL',
}

export async function loginStaging(browser, role) {
  const email = process.env[stagingEmails[role]]
  if (!email || !/^[^@+\s]+\+clerk_test@[^@\s]+$/i.test(email)) {
    throw new Error(`Falta la identidad de prueba de ${role}.`)
  }
  const context = await browser.newContext({ baseURL: staging })
  const page = await context.newPage()
  await page.goto('/sign-in', { waitUntil: 'domcontentloaded' })
  if (new URL(page.url()).origin !== staging) throw new Error('Origen fuera de staging.')
  await page.waitForFunction(() => window.Clerk?.loaded)
  const completed = await page.evaluate(async identifier => {
    const signIn = window.Clerk.client.signIn
    const start = await signIn.create({ identifier, strategy: 'email_code' })
    const result = start.status === 'complete' ? start
      : await signIn.attemptFirstFactor({ strategy: 'email_code', code: '424242' })
    if (result.status !== 'complete' || !result.createdSessionId) return false
    await window.Clerk.setActive({ session: result.createdSessionId })
    return true
  }, email)
  if (!completed) throw new Error(`Clerk no autenticó a ${role}.`)
  const response = await page.request.get('/api/sia/me')
  if (!response.ok()) throw new Error(`SIA no autenticó a ${role}: HTTP ${response.status()}.`)
  const user = await response.json()
  if (user.role !== role || user.email.toLowerCase() !== email.toLowerCase()) {
    throw new Error(`La sesión no corresponde a ${role}.`)
  }
  return { context, page, user }
}
