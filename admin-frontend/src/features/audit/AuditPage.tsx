import { useAdminAuth } from '@/auth/AdminAuthProvider'
import { ConsolePage, Empty, LoadError, Refresh, utcTime } from '@/components/ConsolePage'
import { DateFields, Filters, FilterText, Pager } from '@/components/ReportControls'
import { useReport } from '@/components/useReport'
import { readAudit, type AdminAuditEvent, type AuditFilterValues } from './api'

type AuditPageProps = Readonly<{ accessToken: string | undefined, onSessionExpired: () => void }>
const costFields: Record<string, string> = {
  single_call_cap_usd: '单次上限', period_cap_usd: '周期上限', input_usd_per_m: '输入 / 百万 token', output_usd_per_m: '输出 / 百万 token',
}
const safeDiffFields = new Set([...Object.keys(costFields), 'role', 'classification_purpose', 'classification_role', 'classification_tags', 'meal_role', 'enabled', 'provider', 'model_alias', 'version', 'canonical_name', 'aliases', 'energy_kcal_per_100g', 'protein_g_per_100g', 'fat_g_per_100g', 'carbohydrate_g_per_100g', 'source_name', 'source_url', 'authorization_status', 'eligibility'])
const actionLabels: Readonly<Record<string, string>> = {
  'catalog.disqualify': '标记营养目录不可用',
  'catalog_draft.create': '创建营养目录草稿',
  'catalog_draft.update': '更新营养目录草稿',
  'catalog.embedding_retry': '重试营养目录向量构建',
  'catalog.publish': '发布营养目录',
  'catalog.relation_evidence.create': '新增目录关联证据',
  'catalog.relation_evidence.revoke': '撤销目录关联证据',
  'catalog.review': '审核营养目录',
  'catalog.search_index.backfill': '重建营养目录检索索引',
  'catalog.vector_space.activate': '启用向量检索',
  'catalog.vector_space_build.create': '创建向量检索构建任务',
  'catalog.vector_space_build.retry': '重试向量检索构建',
  'recipe_candidate.classified': '补齐菜谱三维分类',
  'recipe_candidate.classified_batch': '批量补齐三维分类',
  'recipe_candidate.role_changed': '修改餐内角色',
  'recipe_candidate.role_changed_batch': '批量修改餐内角色',
  'recipe_candidate.import': '导入菜谱候选',
  'recipe_candidate.import_batch': '批量导入菜谱候选',
  'role.promote': '授予管理员权限',
  'role.demote': '撤销管理员权限',
  'runtime_config.configure': '更新运行策略',
}
const objectLabels: Readonly<Record<string, string>> = {
  agent_runtime_config_version: '运行策略版本',
  catalog_draft: '营养目录草稿',
  catalog_publication: '营养目录版本',
  catalog_version: '营养目录版本',
  catalog_relation_evidence: '目录关联证据',
  catalog_search_index: '营养目录检索索引',
  catalog_vector_space: '向量检索空间',
  catalog_vector_space_build: '向量检索构建任务',
  managed_recipe_candidate: '菜谱候选',
  managed_recipe_candidate_batch: '菜谱候选批处理',
  user: '用户账号',
}
const opaqueIdentifier = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

const roleLabels: Readonly<Record<string, string>> = { standalone: '单独候选', staple: '主食', protein: '蛋白质菜', vegetable: '蔬菜', side: '其他配菜', drink: '饮品' }
function diffValue(field: string, value: unknown) {
  if (field === 'role') return value === 'admin' ? '管理员' : value === 'user' ? '普通用户' : '—'
  if (field === 'enabled' && typeof value === 'boolean') return value ? '已启用' : '已停用'
  if (field in costFields && value != null) return '$' + String(value).replace(/(\.\d{2,}?)0+$/, '$1')
  if (field === 'meal_role') return roleLabels[String(value)] ?? '—'
  return String(value ?? '—')
}

function diffs(event: AdminAuditEvent) {
  return [...new Set([...Object.keys(event.before), ...Object.keys(event.after)])]
    .filter(field => safeDiffFields.has(field))
    .map(field => ({ field, before: diffValue(field, event.before[field]), after: diffValue(field, event.after[field]) }))
}

function actionLabel(action: string) { return actionLabels[action] ?? '系统操作' }
function objectLabel(event: AdminAuditEvent) {
  const label = objectLabels[event.object_type] ?? '系统记录'
  const name = event.after.canonical_name ?? event.before.canonical_name
  if (typeof name === 'string' && name.trim()) return `${label}：${name}`
  if (event.object_id === 'current-qualified-publications') return `${label}（当前合格目录）`
  return opaqueIdentifier.test(event.object_id) ? `${label}（已记录）` : label
}

const fieldLabels: Record<string, string> = {
  ...costFields, enabled: '启用状态', role: '角色', meal_role: '餐内角色', classification_purpose: '配餐用途', classification_role: '餐内角色',
  classification_tags: '食材标签', provider: '服务商', model_alias: '模型', version: '版本',
}

function Differences({ event }: { event: AdminAuditEvent }) {
  const fields = diffs(event)
  if (!fields.length) return <>—</>
  const rows = fields.map(({ field, before, after }) => <li key={field}>
    <span className="block text-xs text-muted-foreground">{fieldLabels[field] ?? field}</span>
    {before === '—' ? after : `${before} → ${after}`}
  </li>)
  if (fields.length <= 3) return <ul className="grid gap-1.5">{rows}</ul>
  return <details>
    <summary className="py-1 font-medium text-primary">查看 {fields.length} 项</summary>
    <ul className="mt-2 grid gap-2">{rows}</ul>
  </details>
}

export function AuditPage({ accessToken, onSessionExpired }: AuditPageProps) {
  const report = useReport({ accessToken, initial: {} as AuditFilterValues, read: readAudit, onSessionExpired })
  const { filters, change, result, loading, paging } = report
  if (report.denied) return <p className="p-6">无后台访问权限</p>

  return <ConsolePage id="audit-main" title="操作审计" description="按时间倒序查看权限和配置变更，核对操作人、原因及变更前后的值。"
    actions={<Refresh busy={loading || paging} onClick={report.refresh} />}>
    <Filters label="审计筛选" reset={() => report.reset({})}
      count={[filters.actor, filters.object_type, filters.object_id, filters.reason].filter(Boolean).length}
      more={<>
        <FilterText label="操作者" placeholder="邮箱或操作者标识" value={filters.actor} change={actor => change({ actor })} maxLength={320} />
        <FilterText label="对象类型" placeholder="例如 user" value={filters.object_type} change={object_type => change({ object_type })} />
        <FilterText label="对象 ID" placeholder="输入完整 ID" value={filters.object_id} change={object_id => change({ object_id })} maxLength={160} />
        <FilterText label="原因" placeholder="按变更原因查找" value={filters.reason} change={reason => change({ reason })} maxLength={500} />
      </>}>
      <DateFields range={filters} change={change} />
      <FilterText label="操作动作" placeholder="选择或输入动作" list="audit-actions" value={filters.action} change={action => change({ action: Object.keys(actionLabels).find(key => actionLabel(key) === action) ?? action })} />
      <datalist id="audit-actions">{['role.promote', 'role.demote', 'runtime_config.configure'].map(key => <option key={key} value={actionLabel(key)} />)}</datalist>
    </Filters>
    {report.error && <LoadError retry={report.refresh}>{report.error}</LoadError>}
    {loading && <p role="status" className="panel p-5">正在读取操作审计…</p>}
    {result && <section aria-label="操作审计" className="panel">
      <div ref={report.ref} aria-label="操作审计表格" className="data-scroll" role="region" tabIndex={0}>
        <table aria-busy={paging} aria-label="操作审计时间线" className="data-table table-fixed min-w-[960px]">
          <colgroup>{[13, 17, 14, 14, 16, 18, 8].map((width, i) => <col key={i} style={{ width: width + '%' }} />)}</colgroup>
          <thead><tr><th>时间（UTC）</th><th>操作者</th><th>动作</th><th>对象</th><th>原因</th><th>字段差异</th><th>版本</th></tr></thead>
          <tbody>{result.data.items.map(event => <tr key={event.id} className="align-top">
              <td><time dateTime={event.occurred_at}>{utcTime(event.occurred_at).slice(0, 10)}<span className="block text-xs text-muted-foreground">{utcTime(event.occurred_at).slice(11)}</span></time></td>
              <td>{event.actor_label}</td>
              <td className="font-medium">{actionLabel(event.action)}</td>
              <td>{objectLabel(event)}</td>
              <td>{event.reason}</td>
              <td><Differences event={event} /></td>
              <td>{event.related_version ?? '—'}</td>
            </tr>)}</tbody>
        </table>
        {!result.data.items.length && <Empty>该筛选范围内没有审计记录。</Empty>}
      </div>
      <Pager label="操作审计分页" busy={paging} page={result.page} next={!!result.data.next_cursor} go={report.go}>第 {result.page} 页</Pager>
    </section>}
  </ConsolePage>
}

export function AdminAuditPage() {
  const { accessToken, clearSession } = useAdminAuth()
  return <AuditPage accessToken={accessToken} onSessionExpired={clearSession} />
}
