import { expect, test, type Page, type Route } from '@playwright/test'

import { prepareAgentRuntime } from './agent-runtime'
import { clearMailbox, login, registerAndActivate, type E2eAccount } from './auth-helpers'

const threadSnapshot = /\/api\/v1\/agent\/threads\/[0-9a-f-]{36}$/

// Delay delivery until the intermediate state has been checked. No response is mocked.
async function duringRequest(page: Page, pattern: string | RegExp, inspect: () => Promise<void>) {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  const hold = async (route: Route) => {
    await gate
    await route.continue()
  }
  await page.route(pattern, hold)
  try {
    await inspect()
  } finally {
    release()
  }
}

test.describe('safe stream progress', () => {
  test.beforeAll(prepareAgentRuntime)

  test('a real user sees safe analysis stages without internal details and retains keyboard focus', async ({ page, request }) => {
    await clearMailbox(request)
    const account: E2eAccount = { email: 'safe-analysis-progress@example.test', password: 'correct-horse-battery-staple' }
    await page.goto('/register')
    await registerAndActivate(page, request, account)
    await login(page, account, '/app/analyze')

    await page.getByRole('button', { name: '改为文字描述这餐' }).click()
    // The next animation frame focuses the textarea. Let it finish before moving to submit.
    const description = page.getByLabel('餐食描述')
    await expect(description).toBeFocused()
    await description.fill('米饭 100 克')
    const submit = page.getByRole('button', { name: /^(开始分析|正在分析…|刷新分析进度)$/ })
    let submissions = 0
    page.on('request', (req) => {
      if (req.method() === 'POST' && req.url().endsWith('/api/v1/agent/threads')) submissions++
    })
    await duringRequest(page, threadSnapshot, async () => {
      const firstRead = page.waitForRequest(threadSnapshot)
      await duringRequest(page, '**/api/v1/agent/threads', async () => {
        await submit.focus()
        await submit.press('Enter')
        const progress = page.getByRole('region', { name: '分析进度' }).getByRole('status')
        await expect(progress).toContainText('正在识别餐食信息')
        await expect(progress).not.toContainText('分析已完成')
        await expect(page.getByText(/provider|node|stack|reasoning|raw payload/i)).toHaveCount(0)
        await expect(submit).toBeDisabled()
        await expect(submit).toBeFocused()
        await page.keyboard.press('Enter')
      })
      await firstRead
      // The initial POST is already accepted, but no result has reached the browser yet.
      await expect(submit).toHaveAccessibleName('刷新分析进度')
      await expect(submit).toBeFocused()
      const reconnected = page.waitForRequest(threadSnapshot)
      await page.keyboard.press('Enter')
      expect((await reconnected).url()).toBe((await firstRead).url())
    })
    await expect(page.getByRole('heading', { name: '米饭' })).toBeVisible()
    await expect(page.getByRole('region', { name: '分析进度' }).getByRole('status')).toContainText('分析已完成')
    await expect(submit).toHaveAccessibleName('开始分析')
    await expect(submit).toBeFocused()
    expect(submissions).toBe(1)
  })

  for (const activity of ['moderate', 'light'] as const) {
    test(`a real user sees safe planning stages without a synthetic completion (${activity})`, async ({ page, request }) => {
      await clearMailbox(request)
      const account: E2eAccount = { email: `safe-planning-progress-${activity}@example.test`, password: 'correct-horse-battery-staple' }
      await page.goto('/register')
      await registerAndActivate(page, request, account)
      await login(page, account, '/app/plans')

      await page.getByRole('button', { name: '确认时区' }).click()
      await page.getByRole('link', { name: '去填写', exact: true }).click()
      await page.getByRole('button', { name: '填写身体资料与目标' }).click()
      await page.getByLabel('身高').fill('170')
      await page.getByRole('spinbutton', { name: '体重' }).fill('65')
      await page.getByLabel('年龄').fill('30')
      await page.getByLabel('使用女性参数').check()
      await page.getByLabel('日常活动水平').selectOption(activity)
      await page.getByLabel('目标', { exact: true }).selectOption('maintain')
      await page.getByLabel('目标速度').selectOption('maintain')
      await page.getByRole('button', { name: '保存个人资料' }).click()
      await expect(page.getByRole('button', { name: '编辑个人资料' })).toBeVisible()
      await page.getByRole('button', { name: '返回上一页' }).click()
      await page.getByLabel('我已复核以上饮食偏好').check()
      const submit = page.getByRole('button', { name: '生成今日餐单' })
      await duringRequest(page, threadSnapshot, async () => {
        await submit.focus()
        await submit.press('Enter')
        const progress = page.getByRole('region', { name: '计划进度' }).getByRole('status')
        await expect(progress).toContainText('正在读取已确认的资料与饮食偏好')
        await expect(progress).not.toContainText('计划已生成')
        await expect(page.getByText(/provider|node|stack|reasoning|raw payload/i)).toHaveCount(0)
        await expect(submit).toBeFocused()
      })
      const heading = page.getByRole('heading', { name: '今日饮食计划' })
      // The deterministic menu meets the light target. It falls outside the permitted
      // range for moderate activity, which must never be presented as a successful plan.
      if (activity === 'moderate') {
        await expect(page.getByRole('alert')).toContainText('当前可用餐单与营养目标差距过大，不能自动放宽')
        await expect(heading).toHaveCount(0)
        await expect(page.getByText('计划已生成', { exact: true })).toHaveCount(0)
      } else {
        await expect(heading).toBeVisible()
        await expect(page.getByRole('button', { name: '早餐，我吃了' })).toBeVisible()
      }
    })
  }
})
