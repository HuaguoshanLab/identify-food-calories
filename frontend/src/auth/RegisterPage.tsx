import { zodResolver } from '@hookform/resolvers/zod'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useNavigate } from 'react-router-dom'

import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { PasswordInput } from './PasswordInput'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import { AuthApiError, registerAccount } from './api'
import { AuthEntryPage } from './PublicPages'
import { registerSchema, type RegisterValues } from './schemas'

function registrationErrorMessage(error: unknown) {
  if (error instanceof AuthApiError && error.code === 'ACCOUNT_EXISTS') {
    return '此邮箱已注册，请登录或找回密码。'
  }
  if (error instanceof AuthApiError && error.code === 'NETWORK_ERROR') {
    return '暂时无法连接服务，请检查网络后重试。'
  }
  return '服务暂时不可用，请稍后再试。'
}

export function RegisterPage() {
  const navigate = useNavigate()
  const [formError, setFormError] = useState<string>()
  const form = useForm<RegisterValues>({ resolver: zodResolver(registerSchema) })

  async function onSubmit(values: RegisterValues) {
    setFormError(undefined)
    try {
      await registerAccount({ email: values.email, password: values.password })
      navigate('/login', { replace: true, state: { message: '注册成功，请登录。' } })
    } catch (error) {
      setFormError(registrationErrorMessage(error))
    }
  }

  const submitting = form.formState.isSubmitting

  return (
    <AuthEntryPage title="创建账号" description="填写邮箱和密码，即可开始记录。">
      <form className="mt-7 flex flex-col gap-5" noValidate onSubmit={form.handleSubmit(onSubmit)}>
        {formError ? <Alert variant="destructive"><AlertDescription>{formError}</AlertDescription></Alert> : null}
        <div className="grid gap-2">
          <Label htmlFor="register-email" className="text-sm font-semibold">邮箱</Label>
          <Input id="register-email" type="email" placeholder="name@example.com" inputMode="email" autoComplete="email" disabled={submitting} aria-describedby={form.formState.errors.email ? 'register-email-error' : undefined} aria-invalid={Boolean(form.formState.errors.email)} className="h-12 text-base" {...form.register('email')} />
          {form.formState.errors.email ? <p id="register-email-error" className="text-sm text-destructive">{form.formState.errors.email.message}</p> : null}
        </div>
        <div className="grid gap-2">
          <Label htmlFor="register-password" className="text-sm font-semibold">密码</Label>
          <PasswordInput id="register-password" autoComplete="new-password" disabled={submitting} aria-describedby={form.formState.errors.password ? 'register-password-error' : 'register-password-help'} aria-invalid={Boolean(form.formState.errors.password)} className="h-12 text-base" {...form.register('password')} />
          <p id="register-password-help" className="text-sm text-muted-foreground">密码长度为 12 至 128 个字符。</p>
          {form.formState.errors.password ? <p id="register-password-error" className="text-sm text-destructive">{form.formState.errors.password.message}</p> : null}
        </div>
        <div className="grid gap-2">
          <Label htmlFor="register-confirm-password" className="text-sm font-semibold">确认密码</Label>
          <PasswordInput id="register-confirm-password" autoComplete="new-password" disabled={submitting} aria-describedby={form.formState.errors.confirmPassword ? 'register-confirm-password-error' : undefined} aria-invalid={Boolean(form.formState.errors.confirmPassword)} className="h-12 text-base" {...form.register('confirmPassword')} />
          {form.formState.errors.confirmPassword ? <p id="register-confirm-password-error" className="text-sm text-destructive">{form.formState.errors.confirmPassword.message}</p> : null}
        </div>
        <Button disabled={submitting} className="mt-1 h-12 w-full text-base font-semibold" type="submit">
          注册并前往登录{submitting ? '…' : ''}
        </Button>
        <Link className="inline-flex min-h-11 items-center justify-center text-sm font-medium text-primary hover:underline" to="/login">返回登录</Link>
      </form>
    </AuthEntryPage>
  )
}
