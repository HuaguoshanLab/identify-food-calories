import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { expect, test, type Page } from '@playwright/test'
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

test('review uncertain image estimates together, reload, correct and confirm without another upload', async ({ page, request }) => {
  await page.setViewportSize({ width: 320, height: 700 })
  const owner = { email: 'clarification-image@example.test', password: 'Clarification-owner-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, owner)
  await login(page, owner, '/app/analyze')
  let uploads = 0
  page.on('request', r => {
    if (r.method() === 'POST' && r.url().endsWith('/images')) uploads += 1
  })
  await page.getByLabel('从相册选择上传').setInputFiles({
    name: 'meal.png', mimeType: 'image/png',
    buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==', 'base64'),
  })
  const review = page.getByLabel('集中补充信息', { exact: true })
  await expect(review).toBeVisible()
  await expect(review).toContainText('按件数和整份大小')
  await expect(review).toContainText('做法或酱料')
  await expect(page.getByRole('button', { name: '确认并保存' })).toHaveCount(0)
  await page.reload()
  await expect(review).toBeVisible()
  await expect(review.getByRole('button', { name: /保留估算/ })).toHaveCount(2)
  expect(await review.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  const send = review.getByRole('button', { name: '提交补充信息' })
  await send.click()
  await expect(review.getByRole('alert')).toHaveCount(2)
  const keep = review.getByRole('button', { name: /保留估算.*165/ })
  await expect(keep).toHaveAttribute('aria-pressed', 'false')
  await keep.focus()
  await page.keyboard.press('Space')
  await expect(keep).toHaveAttribute('aria-pressed', 'true')
  const grams = review.getByLabel('或填写实际份量')
  await grams.fill('3kg')
  await send.click()
  await expect(review.getByRole('alert')).toContainText('不超过 2000 克')
  await expect(grams).toHaveValue('3kg')
  await expect(keep).toHaveAttribute('aria-pressed', 'true')
  await grams.fill('150g')
  await send.click()
  await expect(page.getByLabel('估算总热量', { exact: true })).toContainText('397.5')
  await expect(review).toHaveCount(0)
  await expect(page.getByText('估算重量', { exact: true })).toHaveCount(1)
  await expect(page.getByRole('button', { name: '确认并保存' })).toBeEnabled()
  await page.reload()
  await expect(page.getByLabel('估算总热量', { exact: true })).toContainText('397.5')
  expect(uploads).toBe(1)
})

test('advisory weight goes straight to a report, survives reload and clears on edit', async ({ page, request }) => {
  await page.setViewportSize({ width: 320, height: 700 })
  const owner = { email: 'optional-image@example.test', password: 'Clarification-owner-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, owner)
  await login(page, owner, '/app/analyze')
  const writes: string[] = []
  page.on('request', r => {
    if (r.method() === 'POST' && /\/(images|input|meal-records)$/.test(r.url())) writes.push(r.url().split('/').pop()!)
  })
  await page.getByLabel('从相册选择上传').setInputFiles({
    name: 'meal.png', mimeType: 'image/png',
    buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64'),
  })
  const hint = page.getByText(/建议核对份量/)
  const card = page.getByLabel('食物明细', { exact: true })
  await expect(hint).toBeVisible()
  await expect(card).toContainText('60g · 360.0 kcal')
  await expect(page.getByLabel('集中补充信息', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '确认并保存' })).toBeEnabled()
  expect(await card.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  await page.reload()
  await expect(hint).toBeVisible()
  expect(writes).toEqual(['images'])
  const edit = page.getByRole('button', { name: '调整食物' })
  await edit.focus()
  await page.keyboard.press('Enter')
  await page.getByLabel('果仁重量（克）').fill('30')
  await page.getByRole('button', { name: '应用修正' }).click()
  await expect(card).toContainText('30g · 180.0 kcal')
  await page.reload()
  await expect(card).toContainText('30g · 180.0 kcal')
  await expect(hint).toHaveCount(0)
  await expect(card.getByText('估算重量')).toHaveCount(0)
  expect(writes).toEqual(['images', 'input'])
})

// serve_clarification.py chooses the fake vision response by image dimensions.
async function uploadFixture(page: Page, scenario: 'topping' | 'measures' | 'stack' | 'invalid') {
  const width = { topping: 4, measures: 3, stack: 5, invalid: 6 }[scenario]
  const writes: string[] = []
  page.on('request', r => {
    if (r.method() === 'POST' && /\/(images|input|meal-records)$/.test(r.url())) writes.push(r.url().split('/').pop()!)
  })
  const png = await page.evaluate(imageWidth => {
    const canvas = document.createElement('canvas')
    canvas.width = imageWidth
    canvas.height = 2
    return canvas.toDataURL('image/png').split(',')[1]!
  }, width)
  await page.getByLabel('从相册选择上传').setInputFiles({
    name: 'meal.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64'),
  })
  return writes
}

test('a small topping disagreement stays visible without an answer or an automatic save', async ({ page, request }) => {
  await page.setViewportSize({ width: 320, height: 700 })
  const owner = { email: 'topping-image@example.test', password: 'Clarification-owner-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, owner)
  await login(page, owner, '/app/analyze')
  const writes = await uploadFixture(page, 'topping')
  const details = page.getByLabel('食物明细', { exact: true })
  await expect(details).toContainText('10g · 5.0 kcal')
  await page.reload()
  await expect(details.getByText(/建议核对份量/)).toHaveCount(1)
  await expect(page.getByLabel('集中补充信息', { exact: true })).toHaveCount(0)
  await expect(page.getByLabel('估算总热量', { exact: true })).toContainText('200.0')
  await expect(page.getByRole('button', { name: '确认并保存' })).toBeEnabled()
  expect(writes).toEqual(['images'])
  await page.getByRole('button', { name: '调整食物' }).click()
  await page.getByLabel('蓝莓重量（克）').fill('4')
  await page.getByRole('button', { name: '应用修正' }).click()
  await expect(details).toContainText('4g · 2.0 kcal')
  await expect(details.getByText(/建议核对份量/)).toHaveCount(0)
  expect(writes).toEqual(['images', 'input'])
})

test('volume and strip checks preserve each original serving through save and later edits', async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const owner = { email: 'measures-image@example.test', password: 'Clarification-owner-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, owner)
  await login(page, owner, '/app/analyze')
  const writes = await uploadFixture(page, 'measures')
  const details = page.getByLabel('食物明细', { exact: true })
  await expect(details).toContainText('120.0g · 60.2 kcal')
  await expect(details).toContainText('32g · 162.2 kcal')
  await expect(page.getByLabel('集中补充信息', { exact: true })).toHaveCount(0)
  await expect(details.getByText(/建议核对份量/)).toHaveCount(1)
  await page.reload()
  await expect(page.getByLabel('估算总热量', { exact: true })).toContainText('222.4')
  expect(writes).toEqual(['images'])
  await page.getByRole('button', { name: '确认并保存' }).click()
  await page.getByRole('link', { name: '查看记录' }).click()
  await expect(details.getByText(/AI 估算份量/)).toHaveCount(2)
  await page.getByRole('link', { name: '编辑餐食记录' }).click()
  await page.getByLabel('烤蔬菜份量（克）').fill('144')
  await page.getByLabel('煎培根份量（克）').fill('40')
  await page.getByRole('button', { name: '保存修改' }).click()
  await expect(page).toHaveURL(/\/app\/records\/[0-9a-f-]+$/)
  await page.reload()
  // Checking only the total would miss two equal and opposite rounding errors.
  await expect(details.getByText('72.3 kcal', { exact: true })).toBeVisible()
  await expect(details.getByText('202.7 kcal', { exact: true })).toBeVisible()
  await expect(details.getByText(/AI 估算份量/)).toHaveCount(0)
  expect(writes).toEqual(['images', 'meal-records'])
})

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


test('heaped food and thick cuts survive refresh without answering or auto-saving', async ({ page, request }) => {
  await page.setViewportSize({ width: 320, height: 700 })
  const owner = { email: 'heaped-image@example.test', password: 'Clarification-owner-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, owner)
  await login(page, owner, '/app/analyze')
  const writes = await uploadFixture(page, 'stack')
  const details = page.getByLabel('食物明细', { exact: true })
  await expect(details).toContainText('70.8g · 177.0 kcal')
  await expect(details).toContainText('144g · 216.0 kcal')
  await page.reload()
  await expect(page.getByLabel('估算总热量', { exact: true })).toContainText('393.0')
  await expect(details.getByText(/建议核对份量/)).toHaveCount(1)
  await expect(page.getByLabel('集中补充信息', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '确认并保存' })).toBeEnabled()
  expect(await details.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(writes).toEqual(['images'])
  await page.getByRole('button', { name: '调整食物' }).click()
  await page.getByLabel('煎香肠重量（克）').fill('40')
  await page.getByLabel('炒饭重量（克）').fill('100')
  await page.getByRole('button', { name: '应用修正' }).click()
  await expect(details).toContainText('40g · 100.0 kcal')
  await page.reload()
  await expect(details).toContainText('100g · 150.0 kcal')
  await expect(page.getByLabel('估算总热量', { exact: true })).toContainText('250.0')
  await expect(details.getByText(/建议核对份量/)).toHaveCount(0)
  expect(writes).toEqual(['images', 'input'])
})

test('invalid vision output stays unsaved after reload and offers text without a second upload', async ({ page, request }) => {
  await page.setViewportSize({ width: 320, height: 700 })
  const owner = { email: 'invalid-measure-image@example.test', password: 'Clarification-owner-2026!' }
  await page.goto('/register')
  await registerAndActivate(page, request, owner)
  await login(page, owner, '/app/analyze')
  const writes = await uploadFixture(page, 'invalid')
  const failed = page.getByRole('alert').filter({ hasText: '图片未能识别' })
  await expect(failed).toBeVisible()
  await page.reload()
  await expect(failed).toBeVisible()
  await expect(page.getByLabel('估算总热量', { exact: true })).toHaveCount(0)
  await expect(page.getByLabel('集中补充信息', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '确认并保存' })).toHaveCount(0)
  await failed.getByRole('button', { name: '改为文字描述这餐' }).click()
  await expect(page.getByLabel('餐食描述')).toBeFocused()
  expect(writes).toEqual(['images'])
})
