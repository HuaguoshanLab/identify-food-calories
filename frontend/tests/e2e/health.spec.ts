import { expect, test } from '@playwright/test'

test('full-stack health starts React and FastAPI without manual services', async ({ page }) => {
  await page.goto('/')

  await expect(page.getByRole('heading', { name: '好好吃饭，轻松记录' })).toBeVisible()

  const health = await page.evaluate(async () => {
    const response = await fetch('/api/v1/health')
    return { status: response.status, body: await response.json() }
  })

  expect(health).toEqual({
    status: 200,
    body: { status: 'ok', version: 'v1' },
  })
})
