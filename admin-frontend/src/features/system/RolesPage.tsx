import { ArrowRight, Check, ShieldCheck, UserRound } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ConsolePage, Empty, LoadError, Refresh } from '@/components/ConsolePage'
import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useAdminAuth } from '@/auth/AdminAuthProvider'
import { readRoles, SystemApiError } from './api'

export function AdminRolesPage() {
  const { accessToken, clearSession } = useAdminAuth()
  const query = useQuery({ enabled: Boolean(accessToken), queryKey: ['admin', 'system', 'roles'], queryFn: () => readRoles(accessToken as string) })
  const secureError = query.error instanceof SystemApiError && [401, 403].includes(query.error.status)
  useEffect(() => { if (secureError) clearSession() }, [clearSession, secureError])
  if (secureError) return <main className="p-8"><h1 className="text-[28px] font-semibold">无后台访问权限</h1></main>
  return <ConsolePage id="admin-roles" title="角色管理" description="对照两种系统角色的权限与账号数量。角色权限固定，暂不支持自定义。"
    actions={<Refresh busy={query.isFetching} onClick={() => void query.refetch()} />}>
    {query.isLoading && <p className="panel p-5" aria-busy="true">正在读取角色…</p>}
    {query.isError && <LoadError retry={() => void query.refetch()}>暂时无法读取角色，请稍后重试。</LoadError>}
    {query.data?.items.length === 0 && <Empty>暂无角色信息</Empty>}
    <div className="grid gap-5 lg:grid-cols-2">
      {query.data?.items.map(role => {
        const admin = role.role === 'admin'
        const Icon = admin ? ShieldCheck : UserRound
        return <section className="panel p-5 sm:p-6" key={role.role}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="flex items-center gap-3 text-xl font-semibold">
              <span className={admin ? 'icon-box' : 'icon-box bg-muted text-muted-foreground'}><Icon /></span>{role.label}
            </h2>
            <span className="text-sm text-muted-foreground"><strong className="mr-1 text-2xl font-semibold tabular-nums text-foreground">{role.account_count}</strong> 个账号</span>
          </div>
          <p className="mt-4 text-sm leading-6 text-muted-foreground">{role.description}</p>
          <h3 className="mt-5 border-t pt-5 text-sm font-semibold">权限范围</h3>
          <ul className="mt-3 grid gap-3 text-sm">{role.permissions.map(permission =>
            <li className="flex gap-3 leading-6" key={permission}><Check aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-primary" />{permission}</li>)}
          </ul>
        </section>
      })}
    </div>
    <div className="panel flex flex-wrap items-center justify-between gap-3 px-5 py-4 text-sm">
      <p>需要授予或撤销权限时，请先核对目标账号并填写变更原因。</p>
      <Link className="btn btn-primary" to="/admin/users">管理账号角色<ArrowRight /></Link>
    </div>
  </ConsolePage>
}
