import { ChevronRight, CloudCheck, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { PlanReport } from '../api/report'
import { formatPlanNumber } from '../format'
import { CompletedPlanningStatus } from './PlanningStatus'
import harvest from './plan-harvest.svg'

export function PlanSummary({ report, saved, disabled, onRegenerate, onShowTargets }: {
  report: PlanReport
  saved?: { plan_date: string; current_version: number } | null
  disabled: boolean
  onRegenerate: () => void
  onShowTargets: () => void
}) {
  const total = report.meals.reduce((sum, meal) => sum + Number(meal.nutrients.energy_kcal), 0)
  const target = report.target.energy_kcal

  const range = `${formatPlanNumber(target.lower)}–${formatPlanNumber(target.upper)} kcal`
  const date = saved?.plan_date.split('-')

  return (
    <div className="@container tabular-nums">
      <div className="relative isolate overflow-hidden rounded-2xl bg-accent px-5 pt-4 pb-1 text-accent-foreground @max-[20rem]:px-4">
        <img alt="" className="absolute inset-y-0 right-1 -z-10 my-auto w-[43%] max-w-44 @max-[20rem]:-right-2" width="200" height="140" src={harvest} />
        <div className="max-w-[62%] @max-[20rem]:max-w-[68%] text-primary [overflow-wrap:anywhere]">
          <h2 className="text-sm font-medium" id="daily-plan-title" tabIndex={-1}>今日饮食计划</h2>
          <p className="mt-1 flex flex-wrap items-baseline gap-x-2 text-sm font-medium">
            <strong className="text-[2.5rem] leading-[1.1] tracking-tight @max-[20rem]:text-4xl">{formatPlanNumber(String(total))}</strong>kcal
          </p>
          <Button aria-label={`目标 ${range}，查看每日目标概览`} variant="ghost" type="button" onClick={onShowTargets}
            className="h-auto min-h-11 max-w-full justify-start gap-1 px-0 text-left text-[13px] font-normal whitespace-normal hover:bg-transparent hover:text-foreground hover:underline @max-[19rem]:text-xs">
            <span className="text-balance">目标 {range}</span>
            <ChevronRight aria-hidden="true" className="size-3.5" />
          </Button>
        </div>
      </div>
      <div className="flex min-h-12 items-center justify-between gap-2 pl-1">
        <div className="min-w-0 text-xs leading-5 text-balance text-muted-foreground">
          {saved && date ? <p className="flex items-center gap-1.5">
            <CloudCheck aria-hidden="true" className="hidden size-4 shrink-0 @min-[19rem]:block" />
            已自动保存 · {Number(date[1])}月{Number(date[2])}日 · 第 {saved.current_version} 版
          </p> : <CompletedPlanningStatus />}
        </div>
        <Button aria-label="重新生成今日计划" className="-mr-1 h-11 gap-1.5 px-2 text-[13px] text-primary"
          disabled={disabled} onClick={onRegenerate} variant="ghost" type="button">
          <RefreshCw aria-hidden="true" className="hidden size-3.5 @min-[19rem]:block" />重新生成
        </Button>
      </div>
    </div>
  )
}
