import { ArrowRight, Eye, EyeOff, Leaf } from 'lucide-react'
import { z } from 'zod'
import { useState } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'

import { useAdminAuth } from './AdminAuthProvider'
import { accessTokenSchema, currentUserSchema } from './session'

const credentialsSchema = z.object({
  email: z.string().trim().email('请输入有效邮箱地址。').max(320),
  password: z.string().min(12, '密码至少需要 12 个字符。').max(128),
}).strict()

function safeReturnTo(value: string | null) {
  return value?.startsWith('/admin/') && !value.startsWith('//') ? value : '/admin/overview'
}

async function requestJson(path: string, init: RequestInit) {
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...init.headers },
  })
  if (!response.ok) throw new Error('request failed')
  return response.json()
}

/**
 * Login only establishes a short-lived browser session. The nested route guard
 * probes DB-RBAC before rendering any administrative navigation or data.
 */
export function AdminLoginPage() {
  const { establishSession, isRestoring, isAuthenticated } = useAdminAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [showPassword, setShowPassword] = useState(false)
  const [errors, setErrors] = useState<Partial<Record<'email' | 'password', string>>>({})
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  async function submit(formData: FormData) {
    const parsed = credentialsSchema.safeParse({ email: formData.get('email'), password: formData.get('password') })
    if (!parsed.success) {
      const fields = parsed.error.flatten().fieldErrors
      setErrors({ email: fields.email?.[0], password: fields.password?.[0] })
      return
    }
    setErrors({})
    setError('')
    setSubmitting(true)
    try {
      const access = accessTokenSchema.parse(await requestJson('/auth/login', {
        body: JSON.stringify(parsed.data), method: 'POST',
      }))
      const identity = currentUserSchema.parse(await requestJson('/users/me', {
        headers: { Authorization: `Bearer ${access.access_token}` }, method: 'GET',
      }))
      if (!identity.is_active) {
        setError('账号尚不可登录。')
        return
      }
      // `/users/me` proves an active identity only; the guard's DB-RBAC probe owns admin UX.
      establishSession({ accessToken: access.access_token, identity: { id: identity.id } })
      navigate(safeReturnTo(searchParams.get('returnTo')), { replace: true })
    } catch {
      setError('邮箱或密码不正确，或账号尚不可登录。')
    } finally {
      setSubmitting(false)
    }
  }

  if (isRestoring) return <main aria-busy="true" className="admin-runtime-root">正在恢复登录…</main>
  if (isAuthenticated) return <Navigate replace to={safeReturnTo(searchParams.get('returnTo'))} />

  return <main className="auth-stage" aria-labelledby="admin-login-title">
    <section className="auth-panel">
      <header>
        <p className="mb-8 flex items-center gap-3 text-lg font-semibold tracking-tight text-primary">
          <span className="icon-box bg-primary text-white"><Leaf aria-hidden="true" /></span>MealNote Admin
        </p>
        <h1 className="text-2xl font-bold" id="admin-login-title">后台登录</h1>
        <p className="mt-2 text-sm text-muted-foreground">请使用已获授权的管理员账号。</p>
      </header>
      <form className="mt-6 grid gap-5" noValidate onSubmit={event => { event.preventDefault(); if (!submitting) void submit(new FormData(event.currentTarget)) }}>
        {error && <p className="admin-error" role="alert">{error}</p>}
        <div className="admin-field">
          <label htmlFor="admin-login-email">邮箱</label>
          <input aria-describedby={errors.email ? 'admin-login-email-error' : undefined} aria-invalid={!!errors.email} autoComplete="email" placeholder="请输入邮箱" className="field-input h-12" id="admin-login-email" name="email" type="email" />
          {errors.email && <p id="admin-login-email-error" className="text-red-700" role="alert">{errors.email}</p>}
        </div>
        <div className="admin-field">
          <label htmlFor="admin-login-password">密码</label>
          <div className="relative">
            <input aria-describedby={errors.password ? 'admin-login-password-error' : undefined} aria-invalid={!!errors.password} autoComplete="current-password" placeholder="请输入密码" className="field-input h-12 pr-12" id="admin-login-password" name="password" type={showPassword ? 'text' : 'password'} />
            <button aria-label={showPassword ? '隐藏密码' : '显示密码'} className="absolute inset-y-0 right-0 grid w-12 place-items-center rounded-lg text-muted-foreground hover:text-primary" type="button" onClick={() => setShowPassword(value => !value)}>
              {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
            </button>
          </div>
          {errors.password && <p id="admin-login-password-error" className="text-red-700" role="alert">{errors.password}</p>}
        </div>
        <button className="btn btn-primary mt-1 h-12" disabled={submitting} type="submit">{submitting ? '正在登录…' : '登录后台'}<ArrowRight aria-hidden="true" /></button>
      </form>
    </section>
  </main>
}
