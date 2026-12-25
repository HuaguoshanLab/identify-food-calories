import { Dialog } from '@base-ui/react/dialog'
import { X } from 'lucide-react'
import { utcTime } from '@/components/ConsolePage'
import type { AdminRun } from './api'

const statusLabels = {
  completed: '完成', failed: '失败', limit_reached: '达到限制', prepared: '已准备', outcome_unknown: '结果未知',
}
export function Status({ status }: { status: keyof typeof statusLabels }) {
  return <span className="status-tag" data-tone={status === 'completed' ? 'success' : status === 'failed' ? 'danger' : 'warning'}>{statusLabels[status]}</span>
}

export function RunDetailDrawer({ run, onClose }: { run?: AdminRun; onClose: () => void }) {
  if (!run) return null
  const facts = [
    ['图版本', run.graph_version], ['模型', [run.model_provider, run.model_version].filter(Boolean).join(' / ') || '—'],
    ['耗时', run.elapsed_ms + ' ms'], ['估算费用', '$' + run.estimated_cost_usd], ['失败码', run.failure_code ?? '—'],
    ...(run.failure_stage ? [['失败阶段', run.failure_stage]] : []),
    ...(run.failure_class ? [['失败类型', run.failure_class]] : []),
  ]
  return <Dialog.Root open onOpenChange={open => { if (!open) onClose() }}>
    <Dialog.Portal>
      <Dialog.Backdrop className="fixed inset-0 z-50 bg-foreground/35 backdrop-blur-[2px]" />
      <Dialog.Popup className="fixed inset-y-0 right-0 z-50 w-full max-w-lg overflow-auto bg-background p-5 shadow-xl outline-none sm:p-6">
        <div className="flex items-center gap-3">
          <Dialog.Title className="text-xl font-semibold">运行详情</Dialog.Title><Status status={run.status} />
          <Dialog.Close aria-label="关闭运行详情" className="btn ml-auto"><X aria-hidden="true" /></Dialog.Close>
        </div>
        <Dialog.Description className="mt-2 text-sm text-muted-foreground">完成于 {utcTime(run.finished_at)} UTC</Dialog.Description>
        <dl className="panel mt-5 divide-y px-4 text-sm">
          {facts.map(([label, value]) => <div key={label} className="flex justify-between gap-4 py-3"><dt className="shrink-0 text-muted-foreground">{label}</dt><dd className="text-right font-medium [overflow-wrap:anywhere]">{value}</dd></div>)}
        </dl>
        <dl className="panel mt-4 grid grid-cols-3 divide-x py-4 text-center">
          {([['图步骤', run.graph_steps], ['模型调用', run.model_calls], ['工具调用', run.tool_calls]] as const).map(([key, count]) => <div key={key}><dt className="text-xs text-muted-foreground">{key}</dt><dd className="mt-1 text-lg font-semibold">{count}</dd></div>)}
        </dl>
        <section aria-label="调用证据" className="mt-6 space-y-3"><h3 className="font-semibold">调用证据</h3>
          {!run.invocations.length && <p className="text-sm text-muted-foreground">无可展示的调用证据。</p>}
          {run.invocations.map((item, index) => <article className="panel space-y-2 p-4 text-sm [overflow-wrap:anywhere]" key={index}>
            <div className="flex items-center justify-between gap-2"><strong>{item.node_name}</strong><Status status={item.status} /></div>
            <p className="text-muted-foreground">第 {item.attempt} 次 · ${item.cost_usd}</p>
            {item.failure_code && <p className="text-red-700">失败码 {item.failure_code}</p>}
            {item.safe_result_digest && <p className="text-xs text-muted-foreground">安全摘要 {item.safe_result_digest}</p>}
          </article>)}
        </section>
      </Dialog.Popup>
    </Dialog.Portal>
  </Dialog.Root>
}
