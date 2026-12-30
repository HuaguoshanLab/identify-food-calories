import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useAdminAuth } from '@/auth/AdminAuthProvider'
import { ConsolePage, Empty, LoadError, Refresh, utcTime } from '@/components/ConsolePage'
import { DateFields, Filters, FilterText, Pager } from '@/components/ReportControls'
import { useReport } from '@/components/useReport'
import { RunMetrics } from '@/components/RunMetrics'
import { readRun, readRunMetrics, readRuns, RunsApiError, type RunFilterValues, type AdminRun } from './api'
import { RunDetailDrawer, Status } from './RunDetailDrawer'

type RunsPageProps = Readonly<{ accessToken: string | undefined, initialFilters?: RunFilterValues, onSessionExpired: () => void }>

function defaultFilters(): RunFilterValues {
  const end = new Date()
  return { occurred_after: new Date(end.getTime() - 86400000).toISOString(), occurred_before: end.toISOString() }
}

function filtersFromSearch(params: URLSearchParams): RunFilterValues {
  const after = params.get('occurred_after')
  const before = params.get('occurred_before')
  const status = params.get('status')
  const dates = after && before && Date.parse(after) <= Date.parse(before)
    ? { occurred_after: new Date(after).toISOString(), occurred_before: new Date(before).toISOString() } : defaultFilters()
  return { ...dates, status: status === 'failed' || status === 'completed' || status === 'limit_reached' ? status : undefined }
}

export function RunsPage({ accessToken, initialFilters, onSessionExpired }: RunsPageProps) {
  const report = useReport({ accessToken, initial: initialFilters ?? defaultFilters(), read: readRuns, summarize: readRunMetrics, onSessionExpired })
  const { filters, change, result, paging, loading } = report
  const [selected, setSelected] = useState<AdminRun>()
  const [opening, setOpening] = useState('')
  const [detailError, setDetailError] = useState(false)
  const [expired, setExpired] = useState(false)
  const requestId = useRef(0)
  useEffect(() => {
    setSelected(undefined)
    setOpening('')
    setDetailError(false)
    return () => { requestId.current++ }
  }, [result, accessToken])

  async function openDetail(id: string) {
    if (!accessToken || opening) return
    const version = ++requestId.current
    setOpening(id)
    setDetailError(false)
    try {
      const run = await readRun(accessToken, id)
      if (requestId.current === version) setSelected(run)
    } catch (error) {
      if (requestId.current !== version) return
      if (error instanceof RunsApiError && [401, 403].includes(error.status)) {
        setExpired(true)
        onSessionExpired()
      } else setDetailError(true)
    } finally {
      if (requestId.current === version) setOpening('')
    }
  }

  if (report.denied || expired) return <p className="p-6">无后台访问权限</p>
  const metrics = result?.summary
  return <ConsolePage id="runs-main" title="运行审计"
    description={metrics ? `${utcTime(metrics.from)} 至 ${utcTime(metrics.to)} UTC · 按完成时间倒序排列` : '按完成时间查询已结束的运行，查看耗时、费用和失败原因。'}
    actions={<Refresh busy={loading || paging} onClick={report.refresh} />}>
    <Filters label="运行筛选" reset={() => report.reset(defaultFilters())}
      count={[filters.graph_version, filters.model, filters.failure_node, filters.failure_code].filter(Boolean).length}
      more={<>
        <FilterText label="图版本" placeholder="输入完整版本" value={filters.graph_version} change={graph_version => change({ graph_version })} />
        <FilterText label="模型（provider:model）" model maxLength={201} placeholder="服务商:模型版本" value={filters.model} change={model => change({ model })} />
        <FilterText label="失败阶段或节点" placeholder="输入完整阶段或节点名称" value={filters.failure_node} change={failure_node => change({ failure_node })} />
        <FilterText label="失败码" placeholder="完整失败码" value={filters.failure_code} change={failure_code => change({ failure_code })} />
      </>}>
      <DateFields range={filters} change={change} required />
      <label>运行状态<select value={filters.status ?? ''} onChange={e => change({ status: (e.target.value || undefined) as RunFilterValues['status'] })}>
        <option value="">全部终态</option><option value="completed">完成</option><option value="failed">失败</option><option value="limit_reached">达到限制</option>
      </select></label>
    </Filters>
    {report.error && <LoadError retry={report.refresh}>{report.error}</LoadError>}
    {loading && <p role="status" className="panel p-5">正在读取运行诊断…</p>}
    {metrics && <RunMetrics metrics={metrics} />}
    {result && <section aria-label="终态运行" className="panel">
      {detailError && <p className="admin-error" role="alert">暂时无法读取运行详情，请重新打开。</p>}
      <div ref={report.ref} aria-label="终态运行表格" className="data-scroll" role="region" tabIndex={0}>
        <table aria-busy={paging} aria-label="终态运行列表" className="data-table min-w-[800px]">
          <thead><tr><th>状态</th><th aria-sort="descending">完成时间（UTC）</th><th>图版本</th><th>模型</th><th>耗时</th><th>失败码</th><th>详情</th></tr></thead>
          <tbody>{result.data.items.map(run => <tr key={run.id}>
            <td><Status status={run.status} /></td>
            <td><time dateTime={run.finished_at}>{utcTime(run.finished_at).slice(0, 10)}<span className="block text-xs text-muted-foreground">{utcTime(run.finished_at).slice(11)}</span></time></td>
            <td className="max-w-44">{run.graph_version}</td>
            <td className="max-w-48">{run.model_version ?? '—'}<span className="block text-xs text-muted-foreground">{run.model_provider}</span></td>
            <td className="whitespace-nowrap">{run.elapsed_ms.toLocaleString('zh-CN')} ms</td>
            <td className="max-w-40">{run.failure_code ?? '—'}</td>
            <td><button aria-label="查看运行详情" className="btn btn-quiet whitespace-nowrap" disabled={!!opening || paging} onClick={() => void openDetail(run.id)}>{opening === run.id ? '读取中…' : '查看详情'}</button></td>
          </tr>)}</tbody>
        </table>
        {!result.data.items.length && <Empty>该筛选范围内没有终态运行。</Empty>}
      </div>
      <Pager label="运行分页" busy={paging} page={result.page} next={!!result.data.next_cursor} go={report.go} totalPages={Math.max(1, Math.ceil((metrics?.terminal_count ?? 0) / 50))}>
        共 {metrics?.terminal_count ?? '—'} 条
      </Pager>
    </section>}
    <RunDetailDrawer run={selected} onClose={() => setSelected(undefined)} />
  </ConsolePage>
}

export function AdminRunsPage() {
  const { accessToken, clearSession } = useAdminAuth()
  const [params] = useSearchParams()
  const initialFilters = useMemo(() => filtersFromSearch(params), [params])
  return <RunsPage accessToken={accessToken} initialFilters={initialFilters} key={JSON.stringify(initialFilters)} onSessionExpired={clearSession} />
}
