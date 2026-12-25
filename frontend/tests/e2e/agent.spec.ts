import { execFile } from 'node:child_process'
import { promisify } from 'node:util'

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
      buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==', 'base64'),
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
      name: 'meal.png',
      mimeType: 'image/png',
      buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==', 'base64'),
    })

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
