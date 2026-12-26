import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { crc32 } from 'node:zlib'

import { expect, test } from '@playwright/test'

import { clearMailbox, login, resetPasswordThroughUi, registerAndActivate, type E2eAccount } from './auth-helpers'

const account: E2eAccount = {
  email: 'agent-direct-grams@example.test',
  password: 'correct-horse-battery-staple',
}

// Runtime admission applies to Fake Providers too; prepare it before any analysis test.
test.beforeAll(async ({ browser, request }) => {
  const context = await browser.newContext()
  const page = await context.newPage()
  const administrator = { email: 'agent-runtime-admin@example.test', password: 'Agent-runtime-admin-2026!' }
  await clearMailbox(request)
  const existingLogin = await page.request.post('/api/v1/auth/login', { data: administrator })
  let administratorExists = false
  if (existingLogin.ok()) {
    const session = await existingLogin.json() as { access_token: string }
    const user = await page.request.get('/api/v1/users/me', { headers: { Authorization: `Bearer ${session.access_token}` } })
    expect(user.ok()).toBeTruthy()
    administratorExists = (await user.json() as { role: string }).role === 'admin'
  } else {
    expect(existingLogin.status()).toBe(401)
    await page.goto('/register')
    await registerAndActivate(page, request, administrator)
    await resetPasswordThroughUi(page, request, { ...administrator, replacementPassword: administrator.password })
  }
  const commands = [
    ...(!administratorExists ? [['bootstrap', '--email', administrator.email, '--reason', 'Agent E2E first-admin fixture']] : []),
    ['runtime-config', '--actor-email', administrator.email, '--reason', 'Agent E2E Fake Provider runtime policy', '--idempotency-key', 'agent-e2e-runtime-policy'],
  ]
  for (const command of commands) {
    await promisify(execFile)('.venv/bin/python', ['tests/run_pg.py', '--env-file', '.env.test.example', '--', '.venv/bin/python', '-m', 'app.admin.cli', ...command], { cwd: '../backend' })
  }
  await context.close()
})

test.describe('meal analysis direct grams contract', () => {
  test('a normally registered user receives the controlled rice snapshot', async ({ page, request }) => {
    await clearMailbox(request)
    await page.goto('/register')
    await registerAndActivate(page, request, account)
    await login(page, account, '/app/analyze')

    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭 100 克')
    await page.getByRole('button', { name: '开始分析' }).click()

    await expect(page.getByLabel('估算总热量', { exact: true })).toBeVisible()
    await expect(page.getByRole('heading', { name: '米饭' })).toBeVisible()
    await expect(page.getByText(/100\s*g\s*·\s*130\.0\s*kcal/)).toBeVisible()
    await expect(page.getByLabel('估算总热量', { exact: true })).toContainText(/130\.0\s*kcal/)
    await expect(page.getByLabel('营养素构成', { exact: true })).toContainText(/蛋白质\s*2\.7\s*g/)
    await expect(page.getByLabel('营养素构成', { exact: true })).toContainText(/脂肪\s*0\.3\s*g/)
    await expect(page.getByLabel('营养素构成', { exact: true })).toContainText(/碳水\s*28\.2\s*g/)
    await expect(page.getByText('普通饮食参考，不替代医疗建议。')).toBeVisible()
  })

  test('a preparation change updates the estimate and subsequent weight edits reuse it', async ({ page, request }) => {
    const user = { ...account, email: 'agent-preparation-edit@example.test' }
    await page.goto('/register')
    await registerAndActivate(page, request, user)
    await login(page, user, '/app/analyze')
    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭 100 克')
    await page.getByRole('button', { name: '开始分析' }).click()
    await expect(page.getByText('100g · 130.0 kcal')).toBeVisible()
    const adjust = page.getByRole('button', { name: '调整食物' })
    const apply = page.getByRole('button', { name: '应用修正' })
    await adjust.click()
    const name = page.getByLabel('米饭名称和做法')
    await name.fill(' ')
    await apply.click()
    await expect(page.getByRole('alert')).toContainText('请填写米饭的名称和做法')
    await name.fill('水煮蛋')
    await apply.click()
    await expect(page.getByRole('heading', { name: '水煮蛋' })).toBeVisible()
    await expect(page.getByText('100g · 155.0 kcal')).toBeVisible()
    for (const [grams, energy] of [['1', '1.6'], ['100', '155.0']]) {
      await adjust.click()
      await page.getByLabel('水煮蛋重量（克）').fill(grams)
      await apply.click()
      await expect(page.getByText(`${grams}g · ${energy} kcal`)).toBeVisible()
      await page.reload()
      await expect(page.getByText(`${grams}g · ${energy} kcal`)).toBeVisible()
    }
    await expect(page.getByLabel('营养素构成', { exact: true })).toContainText(/蛋白质\s*12\.6\s*g/)
    await page.getByRole('button', { name: '确认并保存' }).click()
    await page.getByRole('link', { name: '查看记录' }).click()
    await expect(page.getByRole('heading', { name: '水煮蛋' })).toBeVisible()
    await expect(page.getByText('155.0 kcal').first()).toBeVisible()
  })

  test('a saved analysis stays linked across reload, stale corrections and portion edits', async ({ page, request, context }) => {
    const user = { ...account, email: 'agent-saved-meal@example.test' }
    await page.goto('/register')
    await registerAndActivate(page, request, user)
    await login(page, user, '/app/analyze')
    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭 100 克')
    await page.getByRole('button', { name: '开始分析' }).click()
    const save = page.getByRole('button', { name: '确认并保存' })
    const adjust = page.getByRole('button', { name: '调整食物' })
    const detail = page.getByRole('link', { name: '查看记录' })
    await expect(save).toBeVisible()
    const analysisUrl = page.url()
    const stale = await context.newPage()
    await stale.goto(analysisUrl)
    await stale.getByRole('button', { name: '调整食物' }).click()
    await stale.getByLabel('米饭重量（克）').fill('150')

    await save.click()
    await expect(detail).toBeVisible()
    const recordPath = await detail.getAttribute('href')
    expect(recordPath).toMatch(/^\/app\/records\/[0-9a-f-]+$/)
    await page.reload()
    await expect(detail).toHaveAttribute('href', recordPath!)
    await expect(adjust).toHaveCount(0)
    await expect(save).toHaveCount(0)

    const conflict = stale.waitForResponse(r => r.url().endsWith('/input') && r.request().method() === 'POST')
    await stale.getByRole('button', { name: '应用修正' }).click()
    expect((await conflict).status()).toBe(409)
    await expect(stale.getByRole('link', { name: '查看记录' })).toHaveAttribute('href', recordPath!)
    await stale.close()

    await detail.click()
    await page.getByRole('link', { name: '编辑餐食记录' }).click()
    await page.getByLabel('米饭份量（克）').fill('150')
    await page.getByRole('button', { name: '保存修改' }).click()
    await expect(page).toHaveURL(recordPath!)
    await expect(page.getByLabel('食物明细').getByText('150.0 g', { exact: true })).toBeVisible()
    await expect(page.getByLabel('食物明细').getByText('195.0 kcal', { exact: true })).toBeVisible()
    await page.goto(analysisUrl)
    await expect(detail).toHaveAttribute('href', recordPath!)
    await expect(save).toHaveCount(0)
    await page.getByRole('link', { name: '记录', exact: true }).click()
    await expect(page.getByText(/月.*日 195 kcal · 1 餐/)).toBeVisible()
    await expect(page.getByText('1 餐 · 195 kcal', { exact: true })).toBeVisible()

    await page.goto(recordPath!)
    await page.getByRole('link', { name: '编辑餐食记录' }).click()
    await page.getByRole('button', { name: '删除餐食记录' }).click()
    await page.getByRole('button', { name: '确认删除' }).click()
    await expect(page).toHaveURL('/app/records')
    await page.goto(analysisUrl)
    await expect(page.getByText(/这条餐食记录已删除/)).toBeVisible()
    await expect(detail).toHaveCount(0)
    await expect(save).toHaveCount(0)
  })

  test('simultaneous saves from two tabs return the same record and count one meal', async ({ page, request, context }) => {
    const user = { ...account, email: 'agent-simultaneous-save@example.test' }
    await page.goto('/register')
    await registerAndActivate(page, request, user)
    await login(page, user, '/app/analyze')
    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭 100 克')
    await page.getByRole('button', { name: '开始分析' }).click()
    await expect(page.getByText('100g · 130.0 kcal')).toBeVisible()
    const other = await context.newPage()
    await other.goto(page.url())
    await expect(other.getByText('100g · 130.0 kcal')).toBeVisible()

    // Hold the requests until both tabs have submitted, then forward both unchanged.
    let release!: () => void
    const ready = new Promise<void>((resolve) => { release = resolve })
    const commands: string[] = []
    await context.route('**/api/v1/meal-records', async (route) => {
      if (route.request().method() !== 'POST') return route.continue()
      commands.push(route.request().postDataJSON().command_key)
      if (commands.length === 2) release()
      await ready
      await route.continue()
    })
    const ids = await Promise.all([page, other].map(async (tab) => {
      const result = tab.waitForResponse(r => r.url().endsWith('/meal-records') && r.request().method() === 'POST')
      await tab.getByRole('button', { name: '确认并保存' }).click()
      const response = await result
      expect(response.status()).toBe(201)
      const { id } = await response.json()
      await expect(tab.getByRole('link', { name: '查看记录' })).toHaveAttribute('href', `/app/records/${id}`)
      return id
    }))
    expect(commands).toHaveLength(2)
    expect(new Set(commands).size).toBe(2)
    expect(ids[0]).toBe(ids[1])
    await page.getByRole('link', { name: '记录', exact: true }).click()
    await expect(page.getByText('1 餐 · 130 kcal', { exact: true })).toBeVisible()
  })

  test('a stale tab cannot save an unseen correction or replay a deleted meal', async ({ page, request, context }) => {
    const user = { ...account, email: 'agent-review-revision@example.test' }
    await page.goto('/register')
    await registerAndActivate(page, request, user)
    await login(page, user, '/app/analyze')
    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭 100 克')
    await page.getByRole('button', { name: '开始分析' }).click()
    const save = page.getByRole('button', { name: '确认并保存' })
    const foods = page.getByLabel('食物明细')
    await expect(save).toBeVisible()
    const other = await context.newPage()
    await other.goto(page.url())
    await other.getByRole('button', { name: '调整食物' }).click()
    await other.getByLabel('米饭重量（克）').fill('150')
    await other.getByRole('button', { name: '应用修正' }).click()
    await expect(other.getByLabel('食物明细')).toContainText('150g · 195.0 kcal')
    await expect(foods).toContainText('100g · 130.0 kcal')

    const submit = async () => {
      const response = page.waitForResponse(r => r.url().endsWith('/meal-records') && r.request().method() === 'POST')
      await save.click()
      return response
    }
    const conflict = await submit()
    expect(conflict.status()).toBe(409)
    await expect(foods).toContainText('150g · 195.0 kcal')
    await expect(page.getByText('分析结果已更新，请核对后再保存。')).toBeVisible()
    await expect(page.getByRole('link', { name: '查看记录' })).toHaveCount(0)

    const confirmed = await submit()
    expect(confirmed.status()).toBe(201)
    expect(Number((await confirmed.json()).energy_kcal)).toBe(195)
    await page.getByRole('link', { name: '查看记录' }).click()
    await page.getByRole('link', { name: '编辑餐食记录' }).click()
    await page.getByRole('button', { name: '删除餐食记录' }).click()
    await page.getByRole('button', { name: '确认删除' }).click()
    await expect(page).toHaveURL('/app/records')
    const replay = other.waitForResponse(r => r.url().endsWith('/meal-records') && r.request().method() === 'POST')
    const otherSave = other.getByRole('button', { name: '确认并保存' })
    await otherSave.click()
    expect((await replay).status()).toBe(409)
    await expect(other.getByText(/这条餐食记录已删除/)).toBeVisible()
    await expect(otherSave).toHaveCount(0)
    await expect(other.getByRole('link', { name: '查看记录' })).toHaveCount(0)
  })

  test('estimates a household measure when the user supplies it during clarification', async ({ page, request }) => {
    const user = { ...account, email: 'agent-portion@example.test' }
    await page.goto('/register')
    await registerAndActivate(page, request, user)
    await login(page, user, '/app/analyze')
    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭')
    await page.getByRole('button', { name: '开始分析' }).click()
    await page.getByLabel('份量或克数', { exact: true }).fill('半碗')
    await page.getByRole('button', { name: '提交补充信息' }).click()
    await expect(page.getByLabel('食物明细')).toContainText('75g')
    await expect(page.getByText('估算重量', { exact: true })).toBeVisible()
    await page.reload()
    await expect(page.getByText('估算重量', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: '调整食物' }).click()
    await expect(page.getByLabel('米饭重量（克）')).toHaveValue('75')
    await expect(page.getByRole('button', { name: '确认并保存' })).toBeHidden()
    await page.getByLabel('米饭重量（克）').fill('100')
    await page.getByRole('button', { name: '应用修正' }).click()
    await expect(page.getByLabel('食物明细')).toContainText('100g')
    await expect(page.getByText('估算重量', { exact: true })).toHaveCount(0)
  })

  test('changing the meal slot preserves the estimated weight until the user corrects it', async ({ page, request }) => {
    const user = { ...account, email: 'agent-estimated-weight@example.test' }
    await page.goto('/register')
    await registerAndActivate(page, request, user)
    await login(page, user, '/app/analyze')
    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭')
    await page.getByRole('button', { name: '开始分析' }).click()
    await page.getByLabel('份量或克数', { exact: true }).fill('半碗')
    await page.getByRole('button', { name: '提交补充信息' }).click()
    await expect(page.getByText('估算重量', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: '确认并保存' }).click()
    await page.getByRole('link', { name: '查看记录' }).click()
    const detail = page.getByLabel('食物明细')
    const edit = page.getByRole('link', { name: '编辑餐食记录' })
    await expect(detail).toContainText('75.0 g · AI 估算份量')
    await edit.click()
    await page.getByLabel('餐次', { exact: true }).selectOption('snack')
    const result = page.waitForResponse(r => r.request().method() === 'PATCH' && r.url().includes('/meal-records/'))
    await page.getByRole('button', { name: '保存修改' }).click()
    const response = await result
    expect(response.status()).toBe(200)
    expect(response.request().postDataJSON()).not.toHaveProperty('items')
    await expect(detail).toContainText('75.0 g · AI 估算份量')
    await page.reload()
    await expect(detail).toContainText('75.0 g · AI 估算份量')
    await edit.click()
    await page.getByLabel('米饭份量（克）').fill('150')
    await page.getByRole('button', { name: '保存修改' }).click()
    await expect(detail).toContainText('150.0 g')
    await expect(detail).toContainText('195.0 kcal')
    await expect(detail).not.toContainText('AI 估算份量')
  })

  test('meal analysis reconnect reloads the same authoritative thread without a second analysis command', async ({ page, request }) => {
    await clearMailbox(request)
    await page.goto('/register')
    await registerAndActivate(page, request, {
      email: 'agent-reconnect@example.test',
      password: 'correct-horse-battery-staple',
    })
    await login(page, {
      email: 'agent-reconnect@example.test',
      password: 'correct-horse-battery-staple',
    }, '/app/analyze')

    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭 100 克')
    await page.getByRole('button', { name: '开始分析' }).click()
    await expect(page.getByLabel('估算总热量', { exact: true })).toBeVisible()
    let followupCommands = 0
    page.on('request', (candidate) => {
      if (candidate.method() === 'POST' && /\/api\/v1\/agent\/threads(?:\?|$)/.test(candidate.url())) {
        followupCommands += 1
      }
    })

    await page.reload()

    await expect(page.getByLabel('估算总热量', { exact: true })).toBeVisible()
    await expect(page.getByLabel('估算总热量', { exact: true })).toContainText(/130\.0\s*kcal/)
    expect(followupCommands).toBe(0)
  })

  test('meal analysis resumes a single clarification, applies a correction, and hides a foreign thread', async ({ browser, page, request }) => {
    await clearMailbox(request)
    const owner: E2eAccount = { email: 'agent-resume-owner@example.test', password: 'correct-horse-battery-staple' }
    await page.goto('/register')
    await registerAndActivate(page, request, owner)
    await login(page, owner, '/app/analyze')

    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭')
    await page.getByRole('button', { name: '开始分析' }).click()
    await expect(page.getByRole('heading', { name: '需要补充的信息', exact: true })).toBeVisible()
    await page.getByRole('textbox', { name: '份量或克数', exact: true }).fill('100')
    await page.getByRole('button', { name: '提交补充信息' }).click()
    await expect(page.getByLabel('估算总热量', { exact: true })).toBeVisible()
    const threadId = new URL(page.url()).searchParams.get('thread')
    expect(threadId).toBeTruthy()

    await page.getByRole('button', { name: '调整食物' }).click()
    await page.getByRole('button', { name: '文字修正' }).click()
    await page.getByLabel('修正或排除项目').fill('米饭改为 150 克')
    await page.getByRole('button', { name: '应用修正' }).click()
    await expect(page.getByText(/150\s*g\s*·\s*195\.0\s*kcal/)).toBeVisible()
    await expect(page.getByLabel('估算总热量', { exact: true })).toContainText(/195\.0\s*kcal/)

    const foreignContext = await browser.newContext()
    const foreignPage = await foreignContext.newPage()
    const foreign: E2eAccount = { email: 'agent-foreign@example.test', password: 'correct-horse-battery-staple' }
    await foreignPage.goto('/register')
    await registerAndActivate(foreignPage, request, foreign)
    await login(foreignPage, foreign, '/app/analyze')
    await foreignPage.goto(`/app/analyze?thread=${threadId}`)
    await expect(foreignPage).not.toHaveURL(/thread=/)
    await expect(foreignPage.getByRole('heading', { name: '分析这餐' })).toBeVisible()
    await expect(foreignPage.getByLabel('估算总热量', { exact: true })).toBeHidden()
    await foreignContext.close()
  })

  test('meal analysis delete thread requires confirmation and makes the public thread unavailable', async ({ page, request }) => {
    await clearMailbox(request)
    const deleting: E2eAccount = { email: 'agent-delete@example.test', password: 'correct-horse-battery-staple' }
    await page.goto('/register')
    await registerAndActivate(page, request, deleting)
    await login(page, deleting, '/app/analyze')
    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭 100 克')
    await page.getByRole('button', { name: '开始分析' }).click()
    await expect(page.getByLabel('估算总热量', { exact: true })).toBeVisible()
    const threadId = new URL(page.url()).searchParams.get('thread')
    expect(threadId).toBeTruthy()
    await page.getByRole('button', { name: '删除', exact: true }).click()
    await expect(page.getByRole('alertdialog')).toBeVisible()
    await page.getByRole('button', { name: '确认删除' }).click()
    await expect(page.getByText('删除请求已提交：分析、事件流和本地缓存已关闭，数据将在 24 小时内清理。')).toBeVisible()
    await expect(page).not.toHaveURL(/thread=/)
    await expect(page.getByLabel('估算总热量', { exact: true })).toBeHidden()
    await page.goto(`/app/analyze?thread=${threadId}`)
    await expect(page).not.toHaveURL(/thread=/)
    await expect(page.getByLabel('估算总热量', { exact: true })).toBeHidden()
  })
})

test.describe('multimodal image upload', () => {
  const imageLimit = 10 * 1024 * 1024
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==', 'base64')

  function pngAtLimit() {
    // A valid private ancillary chunk before IEND changes byte size only.
    const chunk = Buffer.alloc(imageLimit - png.length)
    chunk.writeUInt32BE(chunk.length - 12, 0)
    chunk.write('npAD', 4, 'ascii')
    chunk.writeUInt32BE(crc32(chunk.subarray(4, -4)), chunk.length - 4)
    return Buffer.concat([png.subarray(0, -12), chunk, png.subarray(-12)])
  }

  test('a failed image upload retries the same file without switching to text', async ({ page, request }) => {
    const retryAccount: E2eAccount = { email: 'agent-image-retry@example.test', password: 'correct-horse-battery-staple' }
    await page.goto('/register')
    await registerAndActivate(page, request, retryAccount)
    await login(page, retryAccount, '/app/analyze')

    const uploads: string[] = []
    let textCommands = 0
    page.on('request', (candidate) => {
      if (candidate.method() === 'POST' && /\/api\/v1\/agent\/threads$/.test(candidate.url())) textCommands += 1
    })
    await page.route('**/api/v1/agent/threads/*/images', async (route) => {
      uploads.push(route.request().url())
      if (uploads.length === 1) await route.abort('failed')
      else await route.continue()
    })
    await page.getByLabel('从相册选择上传').setInputFiles({
      name: 'meal.png', mimeType: 'image/png',
      buffer: png,
    })
    await expect(page.getByRole('button', { name: '重新尝试', exact: true })).toBeVisible()
    await page.getByRole('button', { name: '重新尝试', exact: true }).click()

    await expect(page.getByText('估算总热量', { exact: true })).toBeVisible()
    await expect(page.getByText('估算重量', { exact: true })).toBeVisible()
    await expect(page.getByRole('img', { name: '已选择的餐食图片' })).toBeVisible()
    await expect(page.getByLabel('餐食描述')).toHaveCount(0)
    expect(uploads).toHaveLength(2)
    expect(uploads[1]).not.toBe(uploads[0])
    expect(textCommands).toBe(0)
  })

  test('a real authenticated page uploads one image and shows an explicitly estimated report', async ({ page, request }) => {
    await clearMailbox(request)
    const imageAccount: E2eAccount = { email: 'agent-image-upload@example.test', password: 'correct-horse-battery-staple' }
    await page.goto('/register')
    await registerAndActivate(page, request, imageAccount)
    await login(page, imageAccount, '/app/analyze')

    let uploadCount = 0
    page.on('request', (candidate) => {
      if (candidate.method() === 'POST' && /\/api\/v1\/agent\/threads\/[^/]+\/images$/.test(candidate.url())) uploadCount += 1
    })
    await page.getByLabel('从相册选择上传').setInputFiles({
      name: 'oversize.png', mimeType: 'image/png', buffer: Buffer.alloc(imageLimit + 1),
    })
    await expect(page.getByText('图片超过 10 MB 限制，请选择更小的文件。')).toBeVisible()
    await expect(page.getByText('正在检查图片')).toHaveCount(0)
    const album = page.getByRole('button', { name: '从相册选择', exact: true })
    await expect(album).toBeVisible()
    await expect(album).toBeEnabled()
    await expect(page.getByRole('img', { name: '已选择的餐食图片' })).toHaveCount(0)
    expect(uploadCount).toBe(0)
    const selected = page.waitForEvent('filechooser')
    await album.click()
    const accepted = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/images'))
    const buffer = pngAtLimit()
    expect(buffer.byteLength).toBe(imageLimit)
    await (await selected).setFiles({ name: 'meal.png', mimeType: 'image/png', buffer })
    expect((await accepted).status()).toBe(202)

    await expect(page.getByLabel('估算总热量', { exact: true })).toBeVisible()
    await expect(page.getByText('估算重量', { exact: true })).toBeVisible()
    await expect(page.getByText('估算重量，可能与实际份量存在偏差。')).toHaveCount(0)
    expect(uploadCount).toBe(1)
  })
})

test.describe('direct preference memory', () => {
  test('a real user can capture, maintain, delete, and refresh an explicit avoidance', async ({ page, request }) => {
    await clearMailbox(request)
    const memoryAccount: E2eAccount = {
      email: 'agent-direct-memory@example.test',
      password: 'correct-horse-battery-staple',
    }
    await page.goto('/register')
    await registerAndActivate(page, request, memoryAccount)
    await login(page, memoryAccount, '/app/analyze')

    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    await page.getByLabel('餐食描述').fill('米饭 100 克，我不吃辣')
    await page.getByRole('button', { name: '开始分析' }).click()
    await expect(page.getByLabel('估算总热量', { exact: true })).toBeVisible()
    await expect(page.getByLabel('估算总热量', { exact: true })).toContainText(/130\.0\s*kcal/)

    await page.getByRole('link', { name: '我的' }).click()
    await page.getByRole('link', { name: '饮食偏好与记忆' }).click()
    await expect(page.getByRole('heading', { name: '饮食偏好与记忆' })).toBeVisible()
    const memoryLink = page.getByRole('link', { name: /忌口 · 不吃辣/ })
    await expect(memoryLink).toBeVisible()
    await expect(page.getByText(/用户直接表达 · 更新于/)).toBeVisible()
    await expect(page.getByText(/fake-direct|request_key|external_memory_id/)).toHaveCount(0)

    await memoryLink.click()
    const memoryId = page.url().match(/\/app\/me\/memories\/([^/]+)\/edit/)?.[1]
    expect(memoryId).toBeTruthy()
    await expect(page.getByLabel('偏好内容')).toHaveValue('不吃辣')
    await page.getByLabel('偏好内容').fill('不吃微辣')
    await page.getByRole('button', { name: '保存修改' }).click()
    await expect(page.getByText('忌口 · 不吃微辣')).toBeVisible()
    await expect(page.getByText(/用户手动维护 · 更新于/)).toBeVisible()

    await page.getByRole('link', { name: /忌口 · 不吃微辣/ }).click()
    await page.getByRole('button', { name: '删除这条记忆' }).click()
    await expect(page.getByRole('alertdialog')).toBeVisible()
    await page.getByRole('button', { name: '确认删除' }).click()
    await expect(page.getByRole('heading', { name: '还没有长期偏好' })).toBeVisible()
    await expect(page.getByText('可以手动添加忌口、口味和饮食目标，也可以在分析一餐时说明。')).toBeVisible()
    await expect(page.getByRole('button', { name: '添加偏好' })).toBeVisible()
    await page.reload()
    await expect(page.getByRole('heading', { name: '还没有长期偏好' })).toBeVisible()
    await expect(page.getByText('可以手动添加忌口、口味和饮食目标，也可以在分析一餐时说明。')).toBeVisible()
    await expect(page.getByRole('button', { name: '添加偏好' })).toBeVisible()
    await page.setViewportSize({ width: 320, height: 932 })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
  })
})
