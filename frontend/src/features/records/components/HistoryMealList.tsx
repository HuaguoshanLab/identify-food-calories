import { Apple, ChevronDown, ChevronRight, Moon, Plus, Sun, Sunrise, Utensils } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { MealIllustration } from '@/components/MealIllustration'
import { Button, buttonVariants } from '@/components/ui/button'
import { routePaths } from '@/routePaths'
import type { DashboardHistoryPage } from '../api/dashboard'
import { formatFoodName } from '../api/foodName'
import { mealSlotLabels } from '../api/mealMetadata'
import { formatDay, formatSummary } from '../format'

const timeFormatter = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit' })
const icons = { breakfast: Sunrise, lunch: Sun, dinner: Moon, snack: Apple }
type Meal = DashboardHistoryPage['groups'][number]['items'][number]

function MealRow({ meal }: { meal: Meal }) {
  const Icon = meal.meal_slot ? icons[meal.meal_slot] : Utensils
  return (
    <Link className="flex min-h-16 items-center gap-2 px-3 py-3 transition-colors hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset active:bg-accent min-[375px]:gap-3 min-[375px]:px-4"
      to={`${routePaths.records}/${meal.id}`}>
      <span className="grid size-9 shrink-0 place-items-center rounded-full bg-accent text-primary"><Icon aria-hidden="true" className="size-5" /></span>
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-baseline gap-x-2">
          <span className="text-[15px] font-semibold">{meal.meal_slot ? mealSlotLabels[meal.meal_slot] : '未分类'}</span>
          <time className="text-xs text-muted-foreground tabular-nums" dateTime={meal.consumed_at}>{timeFormatter.format(new Date(meal.consumed_at))}</time>
        </span>
        {!!meal.food_names?.length && <span className="mt-0.5 line-clamp-2 text-[13px] leading-5 text-muted-foreground [overflow-wrap:anywhere]">{meal.food_names.map(formatFoodName).join('、')}</span>}
      </span>
      <span className="max-w-[38%] text-right text-[15px] font-semibold tabular-nums [overflow-wrap:anywhere]">{formatSummary(meal.totals.energy_kcal)} <span className="text-xs font-normal text-muted-foreground">kcal</span></span>
      <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
    </Link>
  )
}

type HistoryProps = {
  isLoadingMore: boolean
  onLoadMore: (cursor: string) => void
  page: DashboardHistoryPage
  today?: string
  loadFailed?: boolean
}

export function HistoryMealList({ isLoadingMore, onLoadMore, page, today, loadFailed }: HistoryProps) {
  const [showAll, setShowAll] = useState(false)
  // A cursor can split one date across two pages. Keep one disclosure per date.
  const days = new Map<string, Meal[]>()
  for (const group of page.groups) {
    const date = group.consumed_local_date
    days.set(date, [...(days.get(date) ?? []), ...group.items])
  }
  const dates = [...days.keys()]
  const moreDates = !showAll && dates.length > 2
  const cursor = page.next_cursor
  return (
    <section aria-labelledby="history-title" className="space-y-2">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold" id="history-title">历史记录</h2>
        {dates.length > 0 && (
          <Link className="-my-2 inline-flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm font-medium text-primary hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring" to={routePaths.analyze}>
            <Plus aria-hidden="true" className="size-4" />记一餐
          </Link>
        )}
      </div>
      {dates.length === 0 && (
        <div className="rounded-2xl border border-border/70 bg-card p-4 text-center">
          <MealIllustration className="mx-auto w-32" />
          <p className="mt-1 font-semibold">还没有已保存的餐食</p>
          <p className="mt-1 text-sm leading-6 text-muted-foreground">分析后确认保存，就能在这里查看。</p>
          <Link className={buttonVariants({ className: 'mt-4 min-h-11 px-5' })} to={routePaths.analyze}>
            去分析一餐 <ChevronRight aria-hidden="true" />
          </Link>
        </div>
      )}
      {(moreDates ? dates.slice(0, 2) : dates).map((date, index) => {
        const meals = days.get(date)!
        const title = date === today ? '今天' : today?.slice(0, 4) === date.slice(0, 4) ? formatDay(date) : date.slice(0, 4) + '年' + formatDay(date)
        const partial = cursor && date === dates.at(-1)
        return (
          <details key={date} open={index === 0} className="group overflow-hidden rounded-2xl border border-border/70 bg-card">
            <summary className="flex min-h-12 cursor-pointer list-none flex-wrap items-center gap-x-2 px-3 py-2 text-sm hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset min-[375px]:px-4 [&::-webkit-details-marker]:hidden">
              <time dateTime={date} className="font-semibold">{title}</time>
              <span className="ml-auto text-[13px] text-muted-foreground tabular-nums">
                {partial ? `已加载 ${meals.length} 餐` : `${meals.length} 餐 · ${formatSummary(meals.reduce((sum, meal) => sum + Number(meal.totals.energy_kcal), 0))} kcal`}
              </span>
              <ChevronDown aria-hidden="true" className="size-4 text-muted-foreground transition-transform group-open:rotate-180 motion-reduce:transition-none" />
            </summary>
            <div className="divide-y divide-border/60 border-t border-border/60">
              {meals.map(meal => <MealRow key={meal.id} meal={meal} />)}
            </div>
          </details>
        )
      })}
      {moreDates && <Button className="h-11 w-full text-primary" variant="ghost" onClick={() => setShowAll(true)}>查看更早记录<ChevronDown aria-hidden="true" /></Button>}
      {loadFailed && <p role="alert" className="text-center text-sm text-destructive">未能加载更早的记录，请重试。</p>}
      {!moreDates && cursor && <Button className="h-11 w-full" disabled={isLoadingMore} onClick={() => onLoadMore(cursor)} type="button" variant="outline">
        {isLoadingMore ? '正在加载…' : loadFailed ? '重新加载更多记录' : '加载更多记录'}
      </Button>}
    </section>
  )
}
