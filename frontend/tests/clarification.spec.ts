import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { expect, test } from '@playwright/test'
import { login, resetPasswordThroughUi, registerAndActivate } from './e2e/auth-helpers'

// Only the Provider observation and validation fault are scripted in the isolated server.
// Accounts, admission policy, API, graph, tools, checkpoint recovery and browser are real.
test.beforeAll(async ({ browser, request }) => {
  const context = await browser.newContext()
  const page = await context.newPage()
  const admin = { email: 'clarification-admin@example.test', password: 'Clarification-admin-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, admin)
  await resetPasswordThroughUi(page, request, { ...admin, replacementPassword: admin.password })
  for (const command of [
    ['bootstrap', '--email', admin.email, '--reason', 'Isolated clarification browser fixture'],
    ['runtime-config', '--actor-email', admin.email, '--reason', 'Fake clarification runtime policy', '--idempotency-key', 'clarification-policy-v1'],
  ]) {
    await promisify(execFile)('.venv/bin/python', ['tests/run_pg.py', '--env-file', '.env.test.example', '--', '.venv/bin/python', '-m', 'app.admin.cli', ...command], { cwd: '../backend' })
  }
  await context.close()
})

for (const scenario of [
  { id: 'preparation', input: '鸡肉180g，做法不清楚', label: '明确做法的食物名称', answer: '鸡胸肉', energy: '297.0' },
  { id: 'edible', input: '带骨鸡胸肉180g，包含骨头', label: '实际食用的可食部克数', answer: '0.12kg', energy: '198.0' },
]) {
  test(`${scenario.id}: ask, reload and resume without another parse`, async ({ page, request }) => {
    const owner = { email: `clarification-${scenario.id}@example.test`, password: 'Clarification-owner-2026!' }
    await page.goto('/register')
    await registerAndActivate(page, request, owner)
    await login(page, owner, '/app/analyze')
    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill(scenario.input)
    await page.getByRole('button', { name: '开始分析' }).click()
    await expect(page.getByLabel(scenario.label)).toBeVisible()
    await expect(page.getByLabel('估算总热量', { exact: true })).not.toBeVisible()
    await page.reload()
    await expect(page.getByLabel(scenario.label)).toBeVisible()
    if (scenario.id === 'edible') {
      await page.getByLabel(scenario.label).fill('100kg')
      await page.getByRole('button', { name: '提交补充信息' }).click()
      await expect(page.getByRole('alert')).toContainText('不超过 2000 克')
      await expect(page.getByLabel(scenario.label)).toHaveValue('100kg')
    }
    await page.getByLabel(scenario.label).fill(scenario.answer)
    await page.getByRole('button', { name: '提交补充信息' }).click()
    await expect(page.getByLabel('估算总热量', { exact: true })).toContainText(scenario.energy)
  })
}

test('a validation BLOCK ends analysis without a report or grams question', async ({ page, request }) => {
  const owner = { email: 'clarification-block@example.test', password: 'Clarification-owner-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, owner)
  await login(page, owner, '/app/analyze')
  await page.getByRole('button', { name: '改为文字描述这餐' }).click()
  await page.getByLabel('餐食描述').fill('米饭100克')
  await page.getByRole('button', { name: '开始分析' }).click()
  await expect(page.getByRole('alert')).toContainText('本次餐食分析未完成')
  await expect(page.getByLabel('份量或克数', { exact: true })).not.toBeVisible()
  await expect(page.getByLabel('估算总热量', { exact: true })).not.toBeVisible()
})
