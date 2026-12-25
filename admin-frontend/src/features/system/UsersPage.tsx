import { RotateCcw, Search } from 'lucide-react'
import { ConsolePage, Empty, LoadError, Refresh } from '@/components/ConsolePage'
import { Pager } from '@/components/ReportControls'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent } from 'react'

import { useAdminAuth } from '@/auth/AdminAuthProvider'
import { AlertDialog, AlertDialogContent } from '@/components/ui/AlertDialog'
import { changeRole, readUsers, SystemApiError, type AdminUser, type UserFilters } from './api'

function accountStatus(user: AdminUser) {
  if (!user.is_active) return '已停用'
  if (!user.email_verified_at) return '正常（邮箱未验证）'
  return '正常'
}

export function AdminUsersPage() {
  const { accessToken, clearSession, identity } = useAdminAuth()
  const client = useQueryClient()
  const initial: UserFilters = { search: '', role: '', status: '', page: 1, pageSize: 20 }
  const [draft, setDraft] = useState<UserFilters>(initial)
  const [filters, setFilters] = useState<UserFilters>(draft)
  const [selected, setSelected] = useState<AdminUser>()
  const [reason, setReason] = useState('')
  const [message, setMessage] = useState('')
  const cancelRef = useRef<HTMLButtonElement>(null)
  const query = useQuery({ enabled: Boolean(accessToken), queryKey: ['admin', 'system', 'users', filters], queryFn: () => readUsers(accessToken as string, filters) })
  const mutation = useMutation({
    mutationFn: ({ user, reasonText }: { user: AdminUser, reasonText: string }) =>
      changeRole(accessToken as string, user.id, user.role === 'admin' ? 'user' : 'admin', reasonText),
    onSuccess: async result => {
      await client.invalidateQueries({ queryKey: ['admin', 'system'] })
      setMessage(`角色已更新为${result.after_role === 'admin' ? '管理员' : '普通用户'}，操作已记录。`)
      setSelected(undefined)
      setReason('')
    },
  })
  const secureError = [query.error, mutation.error].some(e => e instanceof SystemApiError && [401, 403].includes(e.status))
  useEffect(() => { if (secureError) clearSession() }, [clearSession, secureError])
  if (secureError) return <main className="p-8"><h1 className="text-[28px] font-semibold">无后台访问权限</h1></main>
  const totalPages = query.data ? Math.max(1, Math.ceil(query.data.total / query.data.page_size)) : 1
  function submitFilters(event: FormEvent) {
    event.preventDefault()
    setMessage('')
    setFilters({ ...draft, search: draft.search?.trim(), page: 1 })
  }
  const revoking = selected?.role === 'admin'
  const page = filters.page ?? 1
  return <ConsolePage id="admin-users" title="管理员管理" description="可为已验证邮箱且状态正常的账号授权。不能修改自己的角色。"
    actions={<Refresh busy={query.isFetching} onClick={() => void query.refetch()} />}>
    <form className="filter-panel" onSubmit={submitFilters}>
      <div className="field-grid">
        <label>邮箱<input type="search" onChange={e => setDraft({ ...draft, search: e.target.value })} placeholder="搜索邮箱" value={draft.search} /></label>
        <label>角色<select onChange={e => setDraft({ ...draft, role: e.target.value as UserFilters['role'] })} value={draft.role}>
          <option value="">全部角色</option><option value="admin">管理员</option><option value="user">普通用户</option>
        </select></label>
        <label>状态<select onChange={e => setDraft({ ...draft, status: e.target.value as UserFilters['status'] })} value={draft.status}>
          <option value="">全部状态</option><option value="active">正常</option><option value="inactive">已停用</option><option value="unverified">未验证</option>
        </select></label>
        <div className="flex flex-wrap gap-1">
          <button className="btn btn-primary" type="submit"><Search />查询</button>
          <button className="btn btn-quiet" type="button" onClick={() => { setDraft(initial); setFilters(initial); setMessage('') }}><RotateCcw />重置</button>
        </div>
      </div>
    </form>
    {message && <p className="admin-notice" role="status">{message}</p>}
    {query.isLoading && <p className="panel p-5" aria-busy="true">正在读取账号…</p>}
    {query.isError && <LoadError retry={() => void query.refetch()}>暂时无法读取账号，请稍后重试。</LoadError>}
    {query.data && <section className="panel" aria-label="账号列表">
      <div className="data-scroll" tabIndex={0} role="region" aria-label="账号表格">
        <table className="data-table min-w-[740px]">
          <thead><tr><th>邮箱</th><th>角色</th><th>状态</th><th>注册时间</th><th>操作</th></tr></thead>
          <tbody>{query.data.items.map(user => {
            const own = user.id === identity?.id
            const admin = user.role === 'admin'
            const status = accountStatus(user)
            return <tr key={user.id}>
              <td className="max-w-72 font-medium"><span>{user.email}</span>{own && <span className="ml-2 text-xs text-primary">当前账号</span>}</td>
              <td><span className="status-tag" data-tone={admin ? 'success' : undefined}>{admin ? '管理员' : '普通用户'}</span></td>
              <td className="whitespace-nowrap">{status}</td>
              <td className="whitespace-nowrap">{new Date(user.created_at).toLocaleDateString('zh-CN')}</td>
              <td><button className={admin ? 'btn btn-danger' : 'btn'} disabled={own || (!admin && status !== '正常') || query.isFetching || query.isError}
                onClick={() => { mutation.reset(); setSelected(user); setMessage('') }}>{admin ? '撤销管理员' : '设为管理员'}</button></td>
            </tr>
          })}</tbody>
        </table>
      </div>
      {!query.data.items.length && <Empty>没有符合条件的账号</Empty>}
      <Pager label="账号分页" page={page} totalPages={totalPages} busy={query.isFetching} next={page < totalPages}
        go={target => setFilters({ ...filters, page: target })}>共 {query.data.total} 个账号</Pager>
    </section>}
    <AlertDialog.Root open={!!selected} onOpenChange={open => { if (!open && !mutation.isPending) { setSelected(undefined); setReason('') } }}>
      <AlertDialogContent initialFocus={cancelRef} aria-labelledby="role-change-title">
        <AlertDialog.Title className="text-xl font-semibold" id="role-change-title">确认{revoking ? '撤销管理员' : '设为管理员'}？</AlertDialog.Title>
        <AlertDialog.Description className="mt-3 text-sm leading-6 text-muted-foreground">
          <strong className="mb-3 block break-all rounded-xl bg-muted p-3 text-foreground">{selected?.email}</strong>
          {revoking ? '该账号将立即失去后台访问权限，仍可使用用户端。' : '该账号将获得后台访问、修改模型策略和管理其他账号角色的权限。'}此次操作会写入审计。
        </AlertDialog.Description>
        <label className="admin-field mt-4">变更原因<textarea placeholder="说明此次调整的原因" disabled={mutation.isPending} maxLength={500} onChange={e => setReason(e.target.value)} value={reason} /></label>
        {mutation.error && <p className="admin-error mt-3" role="alert">{mutation.error instanceof SystemApiError && mutation.error.status === 409 ? mutation.error.detail ?? '角色变更冲突，请刷新后重试。' : '暂时无法变更角色，请刷新账号列表后核对。'}</p>}
        <div className="mt-6 flex flex-wrap justify-end gap-3">
          <AlertDialog.Close className="btn" disabled={mutation.isPending} ref={cancelRef}>取消</AlertDialog.Close>
          <button className={revoking ? 'btn btn-danger' : 'btn btn-primary'} disabled={!reason.trim() || mutation.isPending || !selected}
            onClick={() => selected && mutation.mutate({ user: selected, reasonText: reason.trim() })}>
            {mutation.isPending ? '正在提交…' : '确认变更角色'}
          </button>
        </div>
      </AlertDialogContent>
    </AlertDialog.Root>
  </ConsolePage>
}
