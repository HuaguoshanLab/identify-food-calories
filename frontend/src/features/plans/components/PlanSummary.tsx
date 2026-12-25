import { RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { PlanReport } from '../api/report'
import { formatPlanNumber } from '../format'
import { CompletedPlanningStatus } from './PlanningStatus'

export function PlanSummary({ report, saved, disabled, onRegenerate }: {
  report: PlanReport
  saved?: { plan_date: string; current_version: number } | null
  disabled: boolean
  onRegenerate: () => void
}) {
  const total = report.meals.reduce((sum, meal) => sum + Number(meal.nutrients.energy_kcal), 0)
  const target = report.target.energy_kcal
  return (
    <div className="rounded-2xl bg-primary px-4 pt-2 pb-4 text-primary-foreground">
      <div className="flex items-center justify-between gap-1">
        <h2 className="font-semibold" id="daily-plan-title">今日饮食计划</h2>
        <Button aria-label="重新生成今日计划" className="-mr-2 h-11 gap-1.5 px-2 text-[13px] hover:bg-primary-foreground/15 hover:text-primary-foreground"
          disabled={disabled} onClick={onRegenerate} variant="ghost">
          <RefreshCw aria-hidden="true" className="size-4" />重新生成
        </Button>
      </div>
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 tabular-nums">
        <p className="flex items-baseline gap-1.5"><strong className="text-[32px] leading-10">{formatPlanNumber(String(total))}</strong>kcal</p>
        <p className="text-[13px] text-primary-foreground/90">（目标 {formatPlanNumber(target.lower)}–{formatPlanNumber(target.upper)} kcal）</p>
      </div>
      <div className="mt-3 border-t border-primary-foreground/20 pt-3 text-xs leading-5 tabular-nums text-primary-foreground/90 [&_p]:text-inherit">
        {saved ? <p>已自动保存 · {saved.plan_date} · 第 {saved.current_version} 版</p> : <CompletedPlanningStatus />}
      </div>
    </div>
  )
}
