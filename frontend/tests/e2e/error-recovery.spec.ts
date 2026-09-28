import { expect, test } from '@playwright/test'
import { readdir, rename } from 'node:fs/promises'
import { join } from 'node:path'
import { registerAndActivate, login } from './auth-helpers'

test('a missing route asset offers reload and restores the authenticated page', async ({ page, request }) => {
  const account = { email: `recovery-${Date.now()}@example.test`, password: 'Recovery-test-password-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, account)
  await login(page, account)
  await expect(page.getByRole('link', { name: '记录', exact: true })).toBeVisible()
  const assets = join(process.cwd(), 'dist/assets')
  const chunk = (await readdir(assets)).find(name => /^RecordsPage-.*\.js$/.test(name))
  expect(chunk).toBeTruthy()
  const chunkPath = join(assets, chunk!)
  await rename(chunkPath, `${chunkPath}.unavailable`)
  try {
    await page.getByRole('link', { name: '记录', exact: true }).click()
    await expect(page.getByRole('heading', { name: '页面暂时无法显示' })).toBeVisible()
  } finally {
    await rename(`${chunkPath}.unavailable`, chunkPath)
  }
  await page.getByRole('button', { name: '重新加载页面' }).click()
  await expect(page).toHaveURL(/\/app\/records$/)
  await expect(page.getByRole('heading', { name: '饮食记录', exact: true })).toBeVisible()
})
