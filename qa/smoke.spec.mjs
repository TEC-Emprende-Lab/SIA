import { expect, test } from '@playwright/test'

test('la portada y la ruta de entrada están disponibles', async ({ page, request }) => {
  const home = await request.get('/', { maxRedirects: 0 })
  expect(home.status()).toBe(200)
  const signIn = await page.goto('/sign-in', { waitUntil: 'commit' })
  expect(signIn?.status()).toBe(200)
  await expect(page.getByRole('button', { name: /continuar con google/i })).toBeVisible()
})

test('la Web está sana y exige sesión para el expediente', async ({ request }) => {
  const health = await request.get('/api/health', { maxRedirects: 0 })
  expect(health.status()).toBe(200)
  expect(await health.json()).toMatchObject({ status: 'ok', service: 'web' })
  expect((await request.get('/api/sia/users/me', { maxRedirects: 0 })).status()).toBe(401)
  expect((await request.get('/api/sia/entrepreneurships', { maxRedirects: 0 })).status()).toBe(401)
})
