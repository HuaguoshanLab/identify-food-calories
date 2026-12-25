import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ForgotPasswordPage } from './ForgotPasswordPage'
import { LoginPage } from './LoginPage'
import { RegisterPage } from './RegisterPage'
import { ResetPasswordPage } from './ResetPasswordPage'
import { AuthProvider } from './AuthProvider'

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const recoverableRecoveryErrors = [
  ['NETWORK_ERROR', '暂时无法连接服务，请检查网络后重试。'],
  ['UNKNOWN_ERROR', '服务暂时不可用，请稍后重试。'],
  ['CSRF_ORIGIN_INVALID', '请求来源无效，请刷新后重试。'],
] as const

const terminalRecoveryErrors = [
  ['RECOVERY_CONTEXT_INVALID', '恢复信息已失效，请重新开始。'],
  ['RECOVERY_CODE_EXPIRED', '验证码已过期，请重新申请重置。'],
  ['RECOVERY_ATTEMPTS_EXCEEDED', '验证码尝试次数已用尽，请重新申请重置。'],
] as const

function recoveryErrorResponse(code: string) {
  if (code === 'NETWORK_ERROR') {
    return Promise.reject(new TypeError('offline'))
  }
  if (code === 'UNKNOWN_ERROR') {
    return Promise.resolve(jsonResponse({ error: {} }, 500))
  }
  return Promise.resolve(jsonResponse({ error: { code } }, code === 'CSRF_ORIGIN_INVALID' ? 403 : 409))
}

function countRequests(fetchMock: ReturnType<typeof vi.fn>, path: string) {
  return fetchMock.mock.calls.filter(([url]) => String(url).includes(path)).length
}

async function fillResetPasswordForm(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('6 位邮箱验证码'), '123456')
  await user.type(screen.getByLabelText('新密码'), 'correct horse battery')
  await user.type(screen.getByLabelText('确认新密码'), 'correct horse battery')
}

function renderAuthPage(initialEntry: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })

  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <QueryClientProvider client={queryClient}>
        <Routes>
          <Route path="/login" element={<AuthProvider><LoginPage /></AuthProvider>} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>,
  )
}

describe('authentication forms', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('uses permanent labels, autocomplete and client validation for the login form', async () => {
    const user = userEvent.setup()
    renderAuthPage('/login')

    expect(screen.getByRole('button', { name: '登录并继续' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '忘记密码？' })).toHaveAttribute(
      'href',
      '/forgot-password',
    )
    expect(screen.getByLabelText('邮箱')).toHaveAttribute('autocomplete', 'email')
    const password = screen.getByLabelText('密码')
    expect(password).toHaveAttribute('autocomplete', 'current-password')
    expect(password).toHaveAttribute('type', 'password')
    await user.click(screen.getByRole('button', { name: '显示密码' }))
    expect(password).toHaveAttribute('type', 'text')
    await user.click(screen.getByRole('button', { name: '隐藏密码' }))
    expect(password).toHaveAttribute('type', 'password')

    await user.click(screen.getByRole('button', { name: '登录并继续' }))

    expect(await screen.findByText('请输入有效的邮箱地址。')).toBeInTheDocument()
    expect(screen.getByLabelText('邮箱')).toHaveFocus()
  })

  it('registers once and returns directly to login without a challenge', async () => {
    const user = userEvent.setup()
    const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse({ status: 'REGISTERED', next_action: 'login' }, 201))
    vi.stubGlobal('fetch', fetchMock)

    renderAuthPage('/register')
    await user.type(screen.getByLabelText('邮箱'), 'mina@example.com')
    await user.type(screen.getByLabelText('密码'), 'correct horse battery')
    await user.type(screen.getByLabelText('确认密码'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: '注册并前往登录' }))

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    expect(fetchMock.mock.calls[1][0]).toContain('/api/v1/auth/refresh')
    expect(fetchMock.mock.calls[0][0]).toContain('/api/v1/auth/register')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      email: 'mina@example.com',
      password: 'correct horse battery',
    })
    expect(await screen.findByRole('heading', { name: '欢迎回来' })).toBeInTheDocument()
    expect(screen.queryByLabelText('6 位邮箱验证码')).not.toBeInTheDocument()
  })

  it('keeps entry-form progress and field-level errors accessible', async () => {
    const user = userEvent.setup()
    const registerPage = renderAuthPage('/register')

    expect(screen.queryByText('步骤 1/2')).not.toBeInTheDocument()
    const registerEmail = screen.getByLabelText('邮箱')
    expect(registerEmail).toHaveAttribute('aria-invalid', 'false')
    await user.click(screen.getByRole('button', { name: '注册并前往登录' }))
    expect(await screen.findByText('请输入有效的邮箱地址。')).toBeInTheDocument()
    expect(registerEmail).toHaveAttribute('aria-describedby', 'register-email-error')
    registerPage.unmount()

    renderAuthPage('/forgot-password')

    expect(screen.getByText('步骤 1/2')).toBeInTheDocument()
    const forgotEmail = screen.getByLabelText('邮箱')
    expect(forgotEmail).toHaveAttribute('aria-invalid', 'false')
    await user.click(screen.getByRole('button', { name: '发送重置验证码' }))
    expect(await screen.findByText('请输入有效的邮箱地址。')).toBeInTheDocument()
    expect(forgotEmail).toHaveAttribute('aria-describedby', 'forgot-email-error')
  })

  it.each([
    [409, 'ACCOUNT_EXISTS', '此邮箱已注册，请登录或找回密码。'],
    [500, 'SERVER_ERROR', '服务暂时不可用，请稍后再试。'],
    [0, 'NETWORK_ERROR', '暂时无法连接服务，请检查网络后重试。'],
  ] as const)('handles registration failure %s without creating a challenge', async (status, code, message) => {
    const user = userEvent.setup()
    const fetchMock = status === 0 ? vi.fn().mockRejectedValue(new TypeError('offline'))
      : vi.fn().mockResolvedValue(jsonResponse({ error: { code, message } }, status))
    vi.stubGlobal('fetch', fetchMock)
    renderAuthPage('/register')
    await user.type(screen.getByLabelText('邮箱'), 'mina@example.com')
    await user.type(screen.getByLabelText('密码'), 'correct horse battery')
    await user.type(screen.getByLabelText('确认密码'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: '注册并前往登录' }))
    expect(await screen.findByText(message)).toBeVisible()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(screen.queryByLabelText('6 位邮箱验证码')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '注册并前往登录' })).toBeEnabled()
  })

  it.each(recoverableRecoveryErrors)(
    'keeps reset inputs and retries only code verification after %s',
    async (errorCode, errorMessage) => {
      const user = userEvent.setup()
      const fetchMock = vi.fn((url: RequestInfo | URL) => {
        if (String(url).includes('/password-recovery/verify')) {
          return recoveryErrorResponse(errorCode)
        }
        throw new Error(`Unexpected request: ${String(url)}`)
      })
      vi.stubGlobal('fetch', fetchMock)

      renderAuthPage('/reset-password')
      await fillResetPasswordForm(user)
      await user.click(screen.getByRole('button', { name: '更新密码' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(errorMessage)
      expect(screen.queryByText('恢复信息已失效，请重新开始。')).not.toBeInTheDocument()
      expect(screen.getByLabelText('6 位邮箱验证码')).toHaveValue('123456')
      expect(screen.getByLabelText('新密码')).toHaveValue('correct horse battery')
      expect(countRequests(fetchMock, '/password-recovery/verify')).toBe(1)
      expect(countRequests(fetchMock, '/password-recovery/reset')).toBe(0)

      await user.click(screen.getByRole('button', { name: '重新尝试' }))
      await waitFor(() => expect(countRequests(fetchMock, '/password-recovery/verify')).toBe(2))
      expect(countRequests(fetchMock, '/password-recovery/reset')).toBe(0)
    },
  )

  it.each(recoverableRecoveryErrors)(
    'keeps verified reset state and retries only password reset after %s',
    async (errorCode, errorMessage) => {
      const user = userEvent.setup()
      const fetchMock = vi.fn((url: RequestInfo | URL) => {
        if (String(url).includes('/password-recovery/verify')) {
          return Promise.resolve(jsonResponse({ status: 'RECOVERY_CODE_VERIFIED' }))
        }
        if (String(url).includes('/password-recovery/reset')) {
          return recoveryErrorResponse(errorCode)
        }
        throw new Error(`Unexpected request: ${String(url)}`)
      })
      vi.stubGlobal('fetch', fetchMock)

      renderAuthPage('/reset-password')
      await fillResetPasswordForm(user)
      await user.click(screen.getByRole('button', { name: '更新密码' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(errorMessage)
      expect(screen.queryByText('恢复信息已失效，请重新开始。')).not.toBeInTheDocument()
      expect(screen.getByLabelText('6 位邮箱验证码')).toHaveValue('123456')
      expect(screen.getByLabelText('新密码')).toHaveValue('correct horse battery')
      expect(countRequests(fetchMock, '/password-recovery/verify')).toBe(1)
      expect(countRequests(fetchMock, '/password-recovery/reset')).toBe(1)

      await user.click(screen.getByRole('button', { name: '重新尝试' }))
      await waitFor(() => expect(countRequests(fetchMock, '/password-recovery/reset')).toBe(2))
      expect(countRequests(fetchMock, '/password-recovery/verify')).toBe(1)
    },
  )

  it.each(terminalRecoveryErrors)(
    'opens a fresh recovery request from the code-verification terminal error %s',
    async (errorCode, errorMessage) => {
      const user = userEvent.setup()
      vi.stubGlobal('fetch', vi.fn(() => recoveryErrorResponse(errorCode)))

      renderAuthPage('/reset-password')
      await fillResetPasswordForm(user)
      await user.click(screen.getByRole('button', { name: '更新密码' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(errorMessage)
      await user.click(screen.getByRole('link', { name: '重新申请重置' }))
      expect(await screen.findByRole('heading', { name: '忘记密码' })).toBeInTheDocument()
      expect(screen.queryByLabelText('6 位邮箱验证码')).not.toBeInTheDocument()
    },
  )

  it.each(terminalRecoveryErrors)(
    'opens a fresh recovery request from the password-reset terminal error %s',
    async (errorCode, errorMessage) => {
      const user = userEvent.setup()
      const fetchMock = vi.fn((url: RequestInfo | URL) => {
        if (String(url).includes('/password-recovery/verify')) {
          return Promise.resolve(jsonResponse({ status: 'RECOVERY_CODE_VERIFIED' }))
        }
        return recoveryErrorResponse(errorCode)
      })
      vi.stubGlobal('fetch', fetchMock)

      renderAuthPage('/reset-password')
      await fillResetPasswordForm(user)
      await user.click(screen.getByRole('button', { name: '更新密码' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(errorMessage)
      await user.click(screen.getByRole('link', { name: '重新申请重置' }))
      expect(await screen.findByRole('heading', { name: '忘记密码' })).toBeInTheDocument()
      expect(screen.queryByLabelText('6 位邮箱验证码')).not.toBeInTheDocument()
    },
  )

  it('keeps recovery shells public without persisting email, code, or passwords', async () => {
    const user = userEvent.setup()
    renderAuthPage('/forgot-password')

    expect(screen.getByRole('heading', { name: '忘记密码' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('邮箱'), 'mina@example.com')
    await user.click(screen.getByRole('button', { name: '发送重置验证码' }))
    expect(await screen.findByText('服务暂时不可用，请稍后再试。')).toBeInTheDocument()

    renderAuthPage('/reset-password')
    expect(screen.getByRole('heading', { name: '重置密码' })).toBeInTheDocument()
    expect(screen.getByText('步骤 2/2')).toBeInTheDocument()
    expect(screen.getByLabelText('6 位邮箱验证码')).toHaveAttribute(
      'autocomplete',
      'one-time-code',
    )
    expect(screen.getByRole('link', { name: '重新申请重置' })).toHaveAttribute(
      'href',
      '/forgot-password',
    )
  })
})
