import { expect, test, type Page } from '@playwright/test'
import { bootstrapFirstAdmin, registerAndVerify, type Account } from './auth-helpers'

async function login(page: Page, account: Account) {
  const probe = page.waitForResponse(response => response.url().endsWith('/api/v1/admin/probe') && response.status() === 200)
  await page.goto('/admin/login?returnTo=/admin/overview')
  await page.getByLabel('邮箱').fill(account.email)
  await page.getByLabel('密码', { exact: true }).fill(account.password)
  await page.getByRole('button', { name: '登录后台' }).click()
  await probe
}

test('retired food routes never open a management screen or fetch catalog data', async ({page, request}) => {
  const admin = { email: `routes-${Date.now()}@example.test`, password: 'Routes-admin-password-2026!' }
  await registerAndVerify(page, request, admin)
  await bootstrapFirstAdmin(admin)
  const calls: string[] = []
  page.on('request', req => {
    if (/\/api\/v1\/admin\/(catalog|recipe|vector)/.test(req.url())) calls.push(req.url())
  })
  await login(page, admin)
  for (const path of ['catalog', 'recipes', 'vector-retrieval']) {
    await page.goto('/admin/' + path)
    await expect(page).toHaveURL(/\/admin\/overview$/)
    await expect(page.getByTestId('admin-shell')).toBeVisible()
    await expect(page.getByRole('link', {name: /菜谱|营养目录|向量/})).toHaveCount(0)
  }
  expect(calls).toEqual([])
})
