import { useQuery } from '@tanstack/react-query'
import { ArrowRight, ChevronRight, History, Settings2, ShieldCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { useAdminAuth } from '@/auth/AdminAuthProvider'
import { ConsolePage, LoadError, Refresh, utcTime } from '@/components/ConsolePage'
import { RunMetrics, percent } from '@/components/RunMetrics'
import { OverviewApiError, readOverviewMetrics, recentTerminalWindow, type OverviewMetrics } from './api'

type OverviewProps = Readonly<{ accessToken: string | undefined, onSessionExpired: () => void }>

const periods = [[24, '近 24 小时'], [168, '近 7 天'], [720, '近 30 天']] as const
function periodWindow(hours: number) {
  const window = recentTerminalWindow()
  return { ...window, occurred_after: new Date(Date.parse(window.occurred_before) - hours * 3600000).toISOString() }
}

function Diagnostics({ data, href }: { data: OverviewMetrics; href: string }) {
  const failed = Number(data.failure_ratio) * 100
  return <div className="grid gap-4 lg:grid-cols-2">
    <section className="panel p-5">
      <h2 className="font-semibold">失败情况</h2>
      <div className="mt-5 flex flex-wrap items-center gap-6">
        <div className="grid size-32 shrink-0 place-items-center rounded-full" style={{ background: data.terminal_count ? `conic-gradient(#ce592d ${failed}%, #1a8060 0)` : 'var(--muted)' }}>
          <div className="flex size-[106px] flex-col items-center justify-center rounded-full bg-white">
            <strong className="text-xl tabular-nums">{data.terminal_count ? percent(data.failure_ratio) : '—'}</strong><span className="text-xs text-muted-foreground">失败率</span>
          </div>
        </div>
        <div className="min-w-36 flex-1 space-y-2 text-sm text-muted-foreground">
          {data.terminal_count ? <>
            <p className="flex items-center gap-2"><span className="size-2 rounded-full bg-[#ce592d]" />失败</p>
            <p className="flex items-center gap-2"><span className="size-2 rounded-full bg-[#1a8060]" />完成或达到限制</p>
          </> : <p>这段时间还没有结束的运行。</p>}
          <Link className="inline-flex min-h-10 items-center gap-1 font-medium text-primary hover:underline" to={href + '&status=failed'}>排查失败记录 <ArrowRight size={15} /></Link>
        </div>
      </div>
    </section>
    <section className="panel space-y-5 p-5">
      <h2 className="font-semibold">运行耗时分布</h2>
      {([['P50 · 中位耗时', data.p50_elapsed_ms], ['P95 · 95% 的运行在此时间内结束', data.p95_elapsed_ms]] as const).map(([label, value]) => <div key={label}>
        <p className="mb-2 flex flex-wrap items-baseline justify-between gap-1 text-[13px] text-muted-foreground">
          {label}<strong className="text-base font-semibold text-foreground tabular-nums">{value === null ? '暂无数据' : value.toLocaleString('zh-CN') + ' ms'}</strong>
        </p>
        <div className="h-2 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary" style={{ width: (value ?? 0) / Math.max(1, data.p95_elapsed_ms ?? 0) * 100 + '%' }} /></div>
      </div>)}
    </section>
  </div>
}

export function AdminOverviewPage({ accessToken, onSessionExpired }: OverviewProps) {
  const [hours, setHours] = useState(24)
  const [window, setWindow] = useState(() => periodWindow(24))
  const query = useQuery({
    enabled: Boolean(accessToken), retry: false,
    queryFn: () => readOverviewMetrics(accessToken as string, window),
    queryKey: ['admin', 'overview', 'terminal-metrics', window],
  })
  const { data, error } = query
  const denied = error instanceof OverviewApiError && (error.status === 401 || error.status === 403)
  useEffect(() => { if (denied) onSessionExpired() }, [denied, onSessionExpired])
  if (!accessToken || denied) return <p className="p-6" role="alert">{error instanceof OverviewApiError && error.status === 401 ? '登录已失效，请重新登录。' : '无后台访问权限'}</p>
  const range = data ? { occurred_after: data.from, occurred_before: data.to } : window
  const href = '/admin/runs?' + new URLSearchParams(range)
  return <ConsolePage id="overview" title="运行概览" description={`${utcTime(range.occurred_after)} 至 ${utcTime(range.occurred_before)} UTC · 仅统计已结束的运行`}
    actions={<div className="flex flex-wrap items-center gap-2">
      <div className="inline-flex rounded-xl border bg-white p-1" aria-label="统计范围" role="group">
        {periods.map(([n, label]) => <button key={n} aria-pressed={hours === n} className="rounded-lg px-3 py-2 text-[13px] font-medium text-muted-foreground hover:bg-muted aria-pressed:bg-[#e1f3ea] aria-pressed:text-primary" onClick={() => { setHours(n); setWindow(periodWindow(n)) }}>{label}</button>)}
      </div>
      <Refresh busy={query.isFetching} onClick={() => setWindow(periodWindow(hours))} />
    </div>}>
    {query.isLoading && <p role="status" className="panel p-6">正在读取运行概览…</p>}
    {query.isError && <LoadError retry={() => void query.refetch()}>暂时无法读取运行概览，请稍后重试。</LoadError>}
    {data && <>
      <RunMetrics metrics={data} href={href} />
      <Diagnostics data={data} href={href} />
    </>}
    <section className="panel">
      <div className="panel-title">
        <h2>常用操作</h2><Link className="btn btn-primary" to={href}>查看运行审计<ArrowRight aria-hidden="true" /></Link>
      </div>
      <div className="grid gap-2 px-3 pb-3 md:grid-cols-3">
        {[
          { title: '查看模型配置', hint: '服务状态与预算', to: '/admin/model-configs', icon: Settings2 },
          { title: '追溯变更', hint: '操作人、原因与差异', to: '/admin/audit', icon: History },
          { title: '核对权限', hint: '角色范围与账号数', to: '/admin/roles', icon: ShieldCheck },
        ].map(({ title, hint, to, icon: Icon }) => <Link key={to} to={to} className="flex items-center gap-3 rounded-xl p-3 hover:bg-muted">
          <span className="icon-box"><Icon aria-hidden="true" /></span>
          <div><h3 className="text-sm font-semibold">{title}</h3><p className="mt-1 text-xs text-muted-foreground">{hint}</p></div>
          <ChevronRight aria-hidden="true" size={16} className="ml-auto text-muted-foreground" />
        </Link>)}
      </div>
    </section>
  </ConsolePage>
}

export function AdminOverviewRoute() {
  const { accessToken, clearSession } = useAdminAuth()
  return <AdminOverviewPage accessToken={accessToken} onSessionExpired={clearSession} />
}
