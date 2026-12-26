import { ArrowUp, CircleAlert, CircleCheck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { formatPlanNumber, formatTargetGap } from '../format'
import type { PlanReport } from './PlanPage'

const macros = [
  { field: 'protein_g', label: '蛋白质', factor: 4, color: 'var(--macro-protein)' },
  { field: 'fat_g', label: '脂肪', factor: 9, color: 'var(--macro-fat)' },
  { field: 'carbohydrate_g', label: '碳水', factor: 4, color: 'var(--macro-carbs)' },
] as const
const metrics = [['energy_kcal', '能量'], ['protein_g', '蛋白质'], ['fat_g', '脂肪'], ['carbohydrate_g', '碳水']] as const

export function PlanOverview({ report, showEnergy = true, onBackToMenu }: {
  report: PlanReport
  showEnergy?: boolean
  onBackToMenu?: () => void
}) {
  const totals = Object.fromEntries(metrics.map(([field]) => [field, report.meals.reduce((sum, meal) => sum + Number(meal.nutrients[field]), 0)])) as Record<(typeof metrics)[number][0], number>
  const allInRange = metrics.every(([field]) => formatTargetGap(totals[field], report.target[field].lower, report.target[field].upper, '').inRange)
  const StatusIcon = allInRange ? CircleCheck : CircleAlert
  const energy = formatPlanNumber(String(totals.energy_kcal))
  const range = report.target.energy_kcal
  // 色条只表示三大营养素的供能比例，计划热量使用后端餐单能量合计。
  const macroEnergy = macros.reduce((sum, macro) => sum + totals[macro.field] * macro.factor, 0)
  const shares = macros.map((macro) => ({ ...macro, share: macroEnergy > 0 ? totals[macro.field] * macro.factor / macroEnergy * 100 : 0 }))
  return <section aria-labelledby="plan-overview-title">
    <Card className="pb-2 shadow-none max-[360px]:[--card-spacing:--spacing(3)]">
      <CardContent className="space-y-3">
        <div>
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-base font-semibold leading-6" id="plan-overview-title" tabIndex={-1}>每日目标概览</h2>
            {onBackToMenu && (
              <Button type="button" className="-my-2 -mr-2 gap-1 px-2 text-[13px] text-primary" variant="ghost" onClick={onBackToMenu}>
                <ArrowUp aria-hidden="true" className="size-3.5" />返回餐单
              </Button>
            )}
          </div>
          <p className={`mt-1 flex items-center gap-1.5 text-[13px] ${allInRange ? 'text-primary' : 'text-warning'}`}>
            <StatusIcon className="size-4 shrink-0" aria-hidden="true" />
            {allInRange ? '全部指标在目标范围内' : '部分指标未达到原目标，请查看差距'}
          </p>
        </div>
        {showEnergy && <p className="text-sm tabular-nums"><strong>{energy} kcal</strong>（目标 {formatPlanNumber(range.lower)}–{formatPlanNumber(range.upper)} kcal）</p>}
        <figure className="space-y-3">
          <figcaption className="text-xs text-muted-foreground">营养素估算供能占比</figcaption>
          <div className="flex h-2 gap-0.5 overflow-hidden rounded-md" role="img"
            aria-label={`计划总热量 ${energy} kcal；营养素估算供能占比：${shares.map((s) => `${s.label} ${s.share.toFixed(1)}%`).join('，')}`}>
            {shares.map(segment => <span key={segment.field} style={{ width: `${segment.share}%`, backgroundColor: segment.color }} />)}
          </div>
          <dl className="grid grid-cols-3 divide-x divide-border/60 text-center tabular-nums [overflow-wrap:anywhere]">
            {shares.map(macro => {
              const target = report.target[macro.field]
              return (
                <div key={macro.field}>
                  <dt className="flex items-center justify-center gap-1.5 text-[13px] text-muted-foreground">
                    <span aria-hidden="true" className="size-2 shrink-0 rounded-full" style={{ backgroundColor: macro.color }} />
                    {macro.label}
                  </dt>
                  <dd className="mt-0.5 text-lg font-semibold">{macro.share.toFixed(1)}%</dd>
                  <dd className="text-xs text-muted-foreground">{totals[macro.field].toFixed(1)}g</dd>
                  <dd className="sr-only">（{formatPlanNumber(target.lower)}–{formatPlanNumber(target.upper)}g）</dd>
                </div>
              )
            })}
          </dl>
        </figure>
        <div className="border-t border-border/70 pt-3" aria-label="营养目标对照">
          <table className="w-full table-fixed text-[13px] tabular-nums max-[375px]:text-xs [overflow-wrap:anywhere]">
            <caption className="sr-only">目标与实际差距</caption>
            <thead className="text-xs text-muted-foreground"><tr><th className="w-[25%] pb-2 text-left font-normal" scope="col">营养</th><th className="w-[19%] pb-2 text-right font-normal" scope="col">计划值</th><th className="w-[36%] pb-2 text-right font-normal" scope="col">目标范围</th><th className="w-[20%] pb-2 text-right font-normal" scope="col">状态</th></tr></thead>
            <tbody>{metrics.map(([field, label]) => {
              const bounds = report.target[field]
              const unit = field === 'energy_kcal' ? 'kcal' : 'g'
              const gap = formatTargetGap(totals[field], bounds.lower, bounds.upper, unit)
              const status = gap.inRange ? '范围内' : totals[field] < Number(bounds.lower) ? '偏低' : '偏高'
              return <tr key={field} className="border-t border-border/50 align-middle">
                <th className="py-2.5 text-left font-medium" scope="row">{label}<span className="ml-1 text-xs font-normal text-muted-foreground">{unit}</span></th>
                <td className="py-2.5 text-right font-semibold">{Number(totals[field].toFixed(1)).toLocaleString('zh-CN')}</td>
                <td className="py-2.5 text-right text-muted-foreground">{formatPlanNumber(bounds.lower)}–{formatPlanNumber(bounds.upper)}</td>
                <td className={`py-2.5 text-right font-medium ${gap.inRange ? 'text-primary' : 'text-destructive'}`}><span>{status}</span></td>
              </tr>
            })}</tbody>
          </table>
          {!allInRange ? <ul className="space-y-1 border-t border-border/50 pt-2 text-xs text-destructive" aria-label="超出目标的差距">{metrics.map(([field, label]) => {
            const gap = formatTargetGap(totals[field], report.target[field].lower, report.target[field].upper, field === 'energy_kcal' ? 'kcal' : 'g')
            return gap.inRange ? null : <li key={field}>{label}：<span>{gap.label}</span></li>
          })}</ul> : null}
        </div>
      </CardContent>
    </Card>
  </section>
}
