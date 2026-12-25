import { Card, CardContent } from '@/components/ui/card'
import { formatPlanNumber, formatTargetGap } from '../format'
import type { PlanReport } from './PlanPage'

const macros = [
  { field: 'protein_g', label: '蛋白质', factor: 4, color: 'var(--macro-protein)' },
  { field: 'fat_g', label: '脂肪', factor: 9, color: 'var(--macro-fat)' },
  { field: 'carbohydrate_g', label: '碳水', factor: 4, color: 'var(--macro-carbs)' },
] as const
const metrics = [['energy_kcal', '能量'], ['protein_g', '蛋白质'], ['fat_g', '脂肪'], ['carbohydrate_g', '碳水']] as const

export function PlanOverview({ report, showEnergy = true }: { report: PlanReport; showEnergy?: boolean }) {
  const totals = Object.fromEntries(metrics.map(([field]) => [field, report.meals.reduce((sum, meal) => sum + Number(meal.nutrients[field]), 0)])) as Record<(typeof metrics)[number][0], number>
  const allInRange = metrics.every(([field]) => formatTargetGap(totals[field], report.target[field].lower, report.target[field].upper, '').inRange)
  const energy = formatPlanNumber(String(totals.energy_kcal))
  const range = report.target.energy_kcal
  // 色条只表示三大营养素的供能比例，计划热量使用后端餐单能量合计。
  const macroEnergy = macros.reduce((sum, macro) => sum + totals[macro.field] * macro.factor, 0)
  const shares = macros.map((macro) => ({ ...macro, share: macroEnergy > 0 ? totals[macro.field] * macro.factor / macroEnergy * 100 : 0 }))
  return <section aria-labelledby="plan-overview-title">
    <Card>
      <CardContent className="space-y-4">
        <div>
          <h2 className="text-base font-semibold leading-6" id="plan-overview-title">每日目标概览</h2>
          <p className={allInRange ? 'mt-1 text-[13px] text-primary' : 'mt-1 text-[13px] text-warning'}>
            {allInRange ? '全部指标在目标范围内' : '部分指标未达到原目标，请查看差距'}
          </p>
        </div>
        {showEnergy && <p className="text-sm tabular-nums"><strong>{energy} kcal</strong>（目标 {formatPlanNumber(range.lower)}–{formatPlanNumber(range.upper)} kcal）</p>}
        <div className="flex h-2.5 overflow-hidden rounded-full bg-muted" role="img"
          aria-label={`计划总热量 ${energy} kcal；营养素估算供能占比：${shares.map((s) => `${s.label} ${s.share.toFixed(1)}%`).join('，')}`}>
          {shares.map(segment => <span key={segment.field} style={{ width: `${segment.share}%`, backgroundColor: segment.color }} />)}
        </div>
        <dl className="grid grid-cols-3 gap-1 text-center [overflow-wrap:anywhere]">{macros.map((macro) => {
          const target = report.target[macro.field]
          return <div key={macro.field}><dt className="flex items-center justify-center gap-1.5 text-sm font-semibold"><span aria-hidden="true" className="size-2.5 shrink-0 rounded-full" style={{ backgroundColor: macro.color }} />{macro.label}</dt><dd className="mt-1 text-sm font-semibold tabular-nums text-muted-foreground">{totals[macro.field].toFixed(1)}g</dd><dd className="sr-only">（{formatPlanNumber(target.lower)}–{formatPlanNumber(target.upper)}g）</dd></div>
        })}</dl>
        <div className="border-t pt-3" aria-label="营养目标对照">
          <table className="w-full table-fixed text-xs tabular-nums [overflow-wrap:anywhere]">
            <caption className="sr-only">目标与实际差距</caption>
            <thead className="text-muted-foreground"><tr><th className="w-[22%] pb-2 text-left font-normal" scope="col">营养</th><th className="w-[22%] pb-2 text-right font-normal" scope="col">计划值</th><th className="w-[36%] pb-2 text-right font-normal" scope="col">目标范围</th><th className="w-[20%] pb-2 text-right font-normal" scope="col">状态</th></tr></thead>
            <tbody>{metrics.map(([field, label]) => {
              const bounds = report.target[field]
              const unit = field === 'energy_kcal' ? 'kcal' : 'g'
              const gap = formatTargetGap(totals[field], bounds.lower, bounds.upper, unit)
              const status = gap.inRange ? '范围内' : totals[field] < Number(bounds.lower) ? '偏低' : '偏高'
              return <tr key={field} className="border-t border-border/50 align-top">
                <th className="py-3 text-left font-medium" scope="row">{label}<span className="mt-0.5 block text-[10px] font-normal text-muted-foreground">{unit}</span></th>
                <td className="py-3 text-right font-semibold">{Number(totals[field].toFixed(1)).toLocaleString('zh-CN')}</td>
                <td className="py-3 text-right text-muted-foreground">{formatPlanNumber(bounds.lower)}–{formatPlanNumber(bounds.upper)}</td>
                <td className={`py-3 text-right font-medium ${gap.inRange ? 'text-primary' : 'text-destructive'}`}><span>{status}</span></td>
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
