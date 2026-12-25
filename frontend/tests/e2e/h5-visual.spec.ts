import { expect, test } from '@playwright/test'

import {
  clearMailbox,
  createSecondDeviceSession,
  login,
  registerAndActivate,
  type E2eAccount,
} from './auth-helpers'

const visualAccount: E2eAccount = {
  email: 'h5-visual@example.test',
  password: 'h5-visual-password',
}

const screenshotOptions = {
  animations: 'disabled' as const,
  fullPage: true,
}

test.describe('H5 visual and interaction contract', () => {
  test.describe.configure({ mode: 'serial' })
  test.use({ colorScheme: 'light', reducedMotion: 'reduce', viewport: { width: 430, height: 932 } })

  test('captures eight deterministic 430px baselines from a real account lifecycle', async ({ browser, page, request }) => {
    await clearMailbox(request)

    await page.goto('/')
    await expect(page.getByRole('heading', { name: '好好吃饭，轻松记录' })).toBeVisible()
    await expect(page).toHaveScreenshot('landing-430.png', screenshotOptions)

    await page.getByRole('link', { name: '登录' }).click()
    await expect(page.getByRole('heading', { name: '欢迎回来' })).toBeVisible()
    await expect(page).toHaveScreenshot('login-430.png', screenshotOptions)

    await page.getByRole('link', { name: '创建账号' }).click()
    await expect(page.getByRole('heading', { name: '创建账号' })).toBeVisible()
    await expect(page).toHaveScreenshot('register-430.png', screenshotOptions)
    await registerAndActivate(page, request, visualAccount)

    await login(page, visualAccount, '/app/analyze')
    await expect(page.getByRole('heading', { name: '分析这餐' })).toBeVisible()
    await expect(page).toHaveScreenshot('analyze-430.png', screenshotOptions)

    await page.getByRole('link', { name: '我的' }).click()
    await expect(page.getByRole('heading', { name: '我的' })).toBeVisible()
    await expect(page).toHaveScreenshot('me-430.png', screenshotOptions)

    await page.getByRole('link', { name: '账号资料' }).click()
    await expect(page.locator('h1', { hasText: '账号资料' })).toBeVisible()
    await expect(page).toHaveScreenshot('account-430.png', screenshotOptions)

    await page.getByRole('button', { name: '返回上一页' }).click()
    const secondDevice = await createSecondDeviceSession(browser, visualAccount)
    await page.getByRole('link', { name: '登录会话' }).click()
    await expect(page.locator('h1', { hasText: '登录会话' })).toBeVisible()
    await expect(page).toHaveScreenshot('sessions-430.png', {
      ...screenshotOptions,
      mask: [page.getByTestId('session-dates')],
    })

    await page.getByRole('button', { name: '撤销会话' }).click()
    await expect(page.getByRole('alertdialog')).toBeVisible()
    await expect(page).toHaveScreenshot('revoke-dialog-430.png', {
      ...screenshotOptions,
      mask: [page.getByTestId('session-dates')],
    })
    await secondDevice.context.close()
  })

  test('keeps responsive geometry, one scrolling owner, keyboard operations, and tab history observable', async ({ browser, page, request }) => {
    const shellAccount: E2eAccount = { email: 'h5-shell@example.test', password: 'h5-shell-password' }
    // 布局回归可单独执行，不依赖截图用例先创建账号。
    await page.goto('/register')
    await registerAndActivate(page, request, shellAccount)
    await page.setViewportSize({ width: 320, height: 800 })
    await login(page, shellAccount, '/app/me/sessions')
    const secondDevice = await createSecondDeviceSession(browser, shellAccount)
    await page.reload()

    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
    const revokeButton = page.getByRole('button', { name: '撤销会话' }).last()
    await revokeButton.scrollIntoViewIfNeeded()
    const revokeBox = await revokeButton.boundingBox()
    expect(revokeBox?.width).toBeGreaterThanOrEqual(44)

    await revokeButton.click()
    await expect(page.getByRole('alertdialog')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('alertdialog')).toBeHidden()
    await expect(revokeButton).toBeFocused()

    await page.goto('/app/me')
    const skipLink = page.getByRole('link', { name: '跳到主要内容' })
    await skipLink.focus()
    await expect(skipLink).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(page.getByTestId('page-scroll-area')).toBeFocused()

    const profileLink = page.getByRole('link', { name: /个人资料/ })
    await page.keyboard.press('Tab')
    await expect(profileLink).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/\/app\/me\/profile$/)
    await page.goBack()
    await expect(page).toHaveURL(/\/app\/me(?:#main-content)?$/)

    await page.getByRole('link', { name: '分析' }).click()
    await expect(page).toHaveURL(/\/app\/analyze$/)
    await page.goBack()
    await expect(page).toHaveURL(/\/app\/me(?:#main-content)?$/)

    for (const viewport of [768, 1024, 1440]) {
      await page.setViewportSize({ width: viewport, height: 1000 })
      const frame = page.getByTestId('mobile-frame')
      await expect(frame).toBeVisible()
      const box = await frame.boundingBox()
      expect(box?.width).toBe(430)
      expect(Math.abs((box?.x ?? 0) - (viewport - 430) / 2)).toBeLessThanOrEqual(1)
      expect(box?.height).toBe(968)
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
      await expect(page.getByTestId('page-scroll-area')).toHaveCount(1)
      await expect(frame).toHaveCSS('overflow-y', 'hidden')
    }
    await secondDevice.context.close()
  })

  test('floating tabs follow the route and leave the final action accessible', async ({ page, request }, testInfo) => {
    const account = { email: 'tabs@example.test', password: 'tabs-visual-password' }
    await page.goto('/register')
    await registerAndActivate(page, request, account)
    await login(page, account, '/app/analyze')
    const nav = page.getByRole('navigation', { name: '主要导航' })
    const indicator = nav.locator('.tab-indicator')
    const aligned = () => nav.evaluate((dock) => {
      const pill = dock.querySelector('.tab-indicator')!.getBoundingClientRect()
      const active = dock.querySelector('[aria-current="page"]')!.getBoundingClientRect()
      return Math.abs(pill.x - active.x) < 1 && Math.abs(pill.width - active.width) < 1
        && pill.y === active.y && pill.height === active.height
    })
    const main = page.getByRole('main')
    await page.setViewportSize({ width: 390, height: 844 })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await expect(indicator).toHaveCSS('transition-property', 'none')
    for (const [name, path] of [['分析', 'analyze'], ['记录', 'records'], ['计划', 'plans'], ['我的', 'me']]) {
      const link = nav.getByRole('link', { name })
      await link.click()
      await expect(page).toHaveURL(new RegExp(`/app/${path}$`))
      await expect(link).toHaveAttribute('aria-current', 'page')
      await expect(nav.locator('[aria-current]')).toHaveCount(1)
      await expect(indicator).toHaveCSS('background-color', 'rgb(235, 235, 235)')
      await expect(link).toHaveCSS('color', 'rgb(22, 98, 75)')
      await expect(link.locator('svg')).toHaveCSS('color', 'rgb(22, 98, 75)')
      expect(await aligned()).toBe(true)
      expect(await indicator.evaluate((el) => el.getAnimations().length)).toBe(0)
      await expect(main).toHaveJSProperty('scrollTop', 0)
      await page.screenshot({ path: testInfo.outputPath(`tabs-${path}.png`) })
    }
    await page.reload()
    await expect(nav.getByRole('link', { name: '我的' })).toHaveAttribute('aria-current', 'page')
    await page.emulateMedia({ reducedMotion: 'no-preference' })
    await expect(indicator).toHaveCSS('transition-property', 'transform')
    await expect(indicator).toHaveCSS('transition-duration', '0.26s')
    const motion = await indicator.evaluateHandle((el) => {
      const sample = { start: el.getBoundingClientRect().x, during: -1 }
      el.addEventListener('transitionstart', () => {
        requestAnimationFrame(() => { sample.during = el.getBoundingClientRect().x })
      }, { once: true })
      return sample
    })
    await nav.getByRole('link', { name: '分析' }).click()
    await expect(nav.getByRole('link', { name: '分析' })).toHaveAttribute('aria-current', 'page')
    await expect.poll(aligned).toBe(true)
    const { start, during } = await motion.jsonValue()
    expect(during).toBeLessThan(start)
    expect(during).toBeGreaterThan(await indicator.evaluate((el) => el.getBoundingClientRect().x))
    await motion.dispose()
    await nav.getByRole('link', { name: '计划' }).click()
    await nav.getByRole('link', { name: '记录' }).click()
    await expect(nav.getByRole('link', { name: '记录' })).toHaveAttribute('aria-current', 'page')
    await expect.poll(aligned).toBe(true)
    await page.goBack()
    await expect(nav.getByRole('link', { name: '计划' })).toHaveAttribute('aria-current', 'page')
    await expect.poll(aligned).toBe(true)
    await nav.getByRole('link', { name: '我的' }).click()
    await expect(nav.getByRole('link', { name: '我的' })).toHaveAttribute('aria-current', 'page')
    await expect.poll(aligned).toBe(true)
    const last = main.getByRole('link', { name: /登录会话/ })
    for (const [width, height] of [[320, 568], [390, 480], [430, 932], [1024, 800]]) {
      await page.setViewportSize({ width, height })
      await expect(last).toBeVisible()
      const before = await nav.boundingBox()
      await main.evaluate((el) => { el.scrollTop = el.scrollHeight })
      const dock = await nav.boundingBox()
      const frame = await page.getByTestId('mobile-frame').boundingBox()
      const action = await last.boundingBox()
      if (!dock || !frame || !action) throw new Error('Missing tab layout')
      expect(dock).toEqual(before)
      expect(dock.x).toBeGreaterThan(frame.x + 12)
      expect(Math.abs(dock.x + dock.width / 2 - frame.x - frame.width / 2)).toBeLessThan(1)
      expect(dock.y + dock.height).toBeLessThan(frame.y + frame.height)
      expect(action.y + action.height).toBeLessThan(dock.y)
      expect(await main.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
      for (const target of await nav.getByRole('link').all()) {
        const box = await target.boundingBox()
        expect(box?.width).toBeGreaterThanOrEqual(44)
        expect(box?.height).toBeGreaterThanOrEqual(44)
      }
      await page.screenshot({ path: testInfo.outputPath(`tabs-${width}x${height}.png`) })
    }
    await page.setViewportSize({ width: 390, height: 640 })
    const session = await page.context().newCDPSession(page)
    await session.send('Emulation.setSafeAreaInsetsOverride', { insets: { bottom: 34 } })
    await expect(nav).toHaveCSS('margin-bottom', '34px')
    await main.evaluate((el) => { el.scrollTop = el.scrollHeight })
    expect(await last.evaluate((el) => el.getBoundingClientRect().bottom))
      .toBeLessThan(await nav.evaluate((el) => el.getBoundingClientRect().top))
    await page.screenshot({ path: testInfo.outputPath('tabs-safe-area.png') })
    await session.detach()
    await last.click()
    await expect(page).toHaveURL(/\/app\/me\/sessions$/)
    await expect(nav).toHaveCount(0)
  })

  test('meal analysis visual candidate captures the real completed analysis without changing official baseline', async ({ page, request }) => {
    const candidateAccount: E2eAccount = {
      email: 'h5-agent-candidate@example.test',
      password: 'h5-agent-candidate-password',
    }
    await clearMailbox(request)
    await page.goto('/register')
    await registerAndActivate(page, request, candidateAccount)
    await login(page, candidateAccount, '/app/analyze')
    await page.getByLabel('餐食描述').fill('米饭 100 克')
    await page.getByRole('button', { name: '开始分析' }).click()
    await expect(page.getByRole('heading', { name: '营养分析报告' })).toBeVisible()
    await expect(page.getByText('100g · 130.0 kcal')).toBeVisible()
    await expect(page).toHaveScreenshot('analyze-meal-candidate-430.png', screenshotOptions)
  })

  test('image analysis visual candidate captures the real estimated image-analysis report without changing official baseline', async ({ page, request }) => {
    const candidateAccount: E2eAccount = {
      email: 'h5-image-candidate@example.test',
      password: 'h5-image-candidate-password',
    }
    await clearMailbox(request)
    await page.goto('/register')
    await registerAndActivate(page, request, candidateAccount)
    await login(page, candidateAccount, '/app/analyze')
    await page.getByLabel('从相册选择上传').setInputFiles({
      name: 'meal.png',
      mimeType: 'image/png',
      buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==', 'base64'),
    })
    await expect(page.getByRole('heading', { name: '营养分析报告' })).toBeVisible()
    const estimatedWeight = page.getByText('估算重量', { exact: true })
    await expect(estimatedWeight).toBeVisible()
    await estimatedWeight.scrollIntoViewIfNeeded()
    await expect(page).toHaveScreenshot('analyze-image-candidate-430.png', screenshotOptions)
  })
})

test('requires a saved profile from My before planning', async ({ page, request }) => {
  const account: E2eAccount = { email: 'h5-profile-flow@example.test', password: 'h5-profile-password' }
  await page.goto('/register')
  await registerAndActivate(page, request, account)
  await login(page, account, '/app/plans')
  await page.getByRole('button', { name: '确认时区', exact: true }).click()
  await expect(page.getByRole('heading', { name: '尚未设置身体资料' })).toBeVisible()
  await expect(page.getByRole('button', { name: '生成今日餐单' })).toHaveCount(0)
  await page.getByRole('link', { name: '去填写', exact: true }).click()
  await page.getByRole('button', { name: '填写身体资料与目标' }).click()
  await page.getByLabel('身高', { exact: true }).fill('170')
  await page.getByLabel('体重', { exact: true }).fill('65')
  await page.getByLabel('年龄', { exact: true }).fill('30')
  await page.getByLabel('使用女性参数').check()
  await page.getByLabel('日常活动水平').selectOption('moderate')
  await page.getByLabel('目标', { exact: true }).selectOption('maintain')
  await page.getByLabel('目标速度').selectOption('maintain')
  await page.getByRole('button', { name: '保存个人资料' }).click()
  await expect(page.getByRole('button', { name: '编辑个人资料' })).toBeVisible()
  await page.getByRole('button', { name: '返回上一页' }).click()
  await expect(page.getByText('170 cm', { exact: true })).toBeVisible()
  await expect(page.getByText('65 kg', { exact: true })).toBeVisible()
  await expect(page.getByRole('spinbutton')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '生成今日餐单' })).toBeEnabled()
  await page.setViewportSize({ width: 320, height: 740 })
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  await page.getByRole('button', { name: '生成今日餐单' }).click()
  await expect(page.getByText('请先确认已复核本次饮食偏好。')).toBeVisible()
})
