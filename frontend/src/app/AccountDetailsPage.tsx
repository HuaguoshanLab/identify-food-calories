import { useAuth } from '@/auth/useAuth'

const roleLabels: Record<string, string> = {
  admin: '管理员',
  user: '普通用户',
}

/**
 * Account data is intentionally read-only: `/users/me` is the identity authority and provides
 * no account-editing contract. Local draft state here would falsely imply persistence.
 */
export function AccountDetailsPage() {
  const { user } = useAuth()

  // RouteGuards normally renders its identity-recovery boundary before this component. This is a
  // defensive presentation fallback only; it never issues another identity request on its own.
  if (!user) {
    return (
      <section>
        <h2 className="text-xl font-semibold leading-7">无法加载账号信息</h2>
        <p role="alert" className="mt-2 text-[15px] leading-6 text-muted-foreground">请检查网络后重新尝试。</p>
      </section>
    )
  }

  return (
    <section aria-label="账号资料" className="space-y-4">
      <dl className="overflow-hidden rounded-2xl border border-border/70 bg-card text-[15px]">
        <div className="space-y-1 bg-accent p-4">
          <dt className="text-sm text-muted-foreground">邮箱</dt>
          <dd className="break-all text-base font-semibold">{user.email}</dd>
        </div>
        <div className="mx-4 flex items-center justify-between gap-3 border-b border-border/60 py-4">
          <dt className="text-muted-foreground">账号状态</dt>
          <dd className={user.is_active ? 'font-medium text-primary' : 'font-medium text-destructive'}>{user.is_active ? '正常' : '已停用'}</dd>
        </div>
        <div className="flex items-center justify-between gap-3 p-4">
          <dt className="text-muted-foreground">角色</dt>
          <dd className="font-medium">{roleLabels[user.role] ?? '普通用户'}</dd>
        </div>
      </dl>
    </section>
  )
}
