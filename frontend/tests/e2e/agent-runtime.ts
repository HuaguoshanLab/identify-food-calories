import { execFile } from 'node:child_process'
import { promisify } from 'node:util'

import { expect, type APIRequestContext, type Browser } from '@playwright/test'

import { clearMailbox, resetPasswordThroughUi, registerAndActivate } from './auth-helpers'

// Runtime admission applies to Fake Providers too; prepare it before any analysis test.
export async function prepareAgentRuntime({ browser, request }: { browser: Browser; request: APIRequestContext }) {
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
}
