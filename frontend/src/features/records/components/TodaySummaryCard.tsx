import type { DashboardOverview } from '../api/dashboard'
import { formatDay, formatSummary } from '../format'

const nutrients = [
  ['蛋白质', 'protein_g'], ['脂肪', 'fat_g'], ['碳水', 'carbohydrate_g'],
] as const

function macroState(value: string, range: { lower: string; upper: string }) {
  return Number(value) < Number(range.lower) ? '偏低' : Number(value) > Number(range.upper) ? '偏高' : '适中'
}

type SummaryOverview = { today: DashboardOverview['today']; target_eligibility?: DashboardOverview['target_eligibility'] }

export function TodaySummaryCard({ overview }: { overview: SummaryOverview }) {
  const { today, target_eligibility: eligibility } = overview
  const target = eligibility?.eligible ? eligibility.target : null
  return (
    <section className="rounded-2xl bg-primary p-4 text-primary-foreground" aria-labelledby="today-summary-title">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-semibold" id="today-summary-title">今日已记录摄入</h2>
        <time className="text-[13px] text-primary-foreground/90" dateTime={today.consumed_local_date}>{formatDay(today.consumed_local_date)}</time>
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-x-3">
        <p className="break-all text-[36px] font-semibold leading-11 tracking-tight tabular-nums">
          {formatSummary(today.totals.energy_kcal)} <span className="text-sm font-normal tracking-normal">kcal</span>
        </p>
        <span className="rounded-full bg-primary-foreground/15 px-2.5 py-1 text-xs tabular-nums">{today.meal_count} 餐</span>
      </div>
      <p className="mt-1 text-xs leading-5 text-primary-foreground/85 tabular-nums">
        {target ? `每日目标 ${formatSummary(target.energy_kcal.lower)}–${formatSummary(target.energy_kcal.upper)} kcal` : '尚未获得可用的营养目标'}
      </p>
      <dl aria-label="已记录营养素" className="mt-3 grid grid-cols-3 divide-x divide-primary-foreground/20 border-t border-primary-foreground/20 pt-3">
        {nutrients.map(([label, key]) => {
          const state = target && today.meal_count ? macroState(today.totals[key], target[key]) : null
          return (
            <div className="min-w-0 pl-3 first:pl-0 min-[375px]:pl-5" key={key}>
              <dt className="text-[13px] text-primary-foreground/90">{label}</dt>
              <dd className="mt-0.5 break-all text-lg font-semibold tabular-nums">{formatSummary(today.totals[key])}<span className="ml-1 text-xs font-normal">g</span></dd>
              {state && <dd aria-label={`${label}目标状态：${state}`} className="mt-0.5 text-xs text-primary-foreground/90">{state}</dd>}
            </div>
          )
        })}
      </dl>
    </section>
  )
}
