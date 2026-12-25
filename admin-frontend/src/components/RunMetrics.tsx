import { Activity, ArrowUpRight, CircleDollarSign, CircleAlert, Timer } from 'lucide-react'
import { Link } from 'react-router-dom'

type Metrics = {
  terminal_count: number
  failure_ratio: string
  p50_elapsed_ms: number | null
  p95_elapsed_ms: number | null
  total_cost_usd: string
}

export function percent(ratio: string) {
  return new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 2 }).format(Number(ratio))
}

export function RunMetrics({ metrics, href }: { metrics: Metrics; href?: string }) {
  const duration = (value: number | null) => value?.toLocaleString('zh-CN') ?? '—'
  const cards = [
    { icon: Activity, label: href ? '总终态运行数' : '终态运行数', value: metrics.terminal_count.toLocaleString('zh-CN'), color: '' },
    { icon: CircleAlert, label: '失败率', value: metrics.terminal_count ? percent(metrics.failure_ratio) : '—', color: 'bg-orange-50 text-orange-800' },
    { icon: Timer, label: 'P50 / P95 耗时', value: `${duration(metrics.p50_elapsed_ms)} / ${duration(metrics.p95_elapsed_ms)}`, unit: 'ms', color: 'bg-sky-50 text-sky-800' },
    { icon: CircleDollarSign, label: '总估算费用', value: '$' + metrics.total_cost_usd.replace(/(\.\d{2,}?)0+$/, '$1'), color: 'bg-violet-50 text-violet-800' },
  ]
  return <section aria-label="运行指标" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
    {cards.map(({ label, value, icon: Icon, color, unit }, index) => {
      const primary = index === 0 && !!href
      const content = <>
        <div className="flex items-center gap-2 text-[13px] font-medium">
          <span className={`icon-box size-8 rounded-lg [&>svg]:size-4 ${primary ? 'bg-white/15 text-white' : color}`}><Icon aria-hidden="true" /></span>
          {label}{href && <ArrowUpRight className="ml-auto hidden opacity-60 sm:block" size={16} aria-hidden="true" />}
        </div>
        <p className="admin-numeric mt-3 text-xl font-semibold tracking-tight [overflow-wrap:anywhere] xl:text-[26px]">{value}{unit && <span className="ml-1 text-sm font-normal">{unit}</span>}</p>
      </>
      return href ? <Link key={label} aria-label={label} className={`panel p-3 hover:border-primary motion-safe:transition motion-safe:hover:-translate-y-0.5 sm:p-5 ${primary ? 'border-primary bg-primary text-white' : ''}`} to={index === 1 ? href + '&status=failed' : href}>{content}</Link>
        : <div key={label} className="panel p-3 sm:px-4">{content}</div>
    })}
  </section>
}
