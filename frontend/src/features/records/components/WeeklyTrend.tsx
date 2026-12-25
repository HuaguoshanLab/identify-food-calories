import { useRef, useState } from 'react'
import type { DashboardOverview } from '../api/dashboard'
import { formatDay } from '../format'

type Day = DashboardOverview['week'][number]
const energy = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 0 })

function label(day: Day) {
  return `${formatDay(day.consumed_local_date)} ${energy.format(Number(day.totals.energy_kcal))} kcal`
}

export function WeeklyTrend({ week, today }: { week: readonly Day[]; today?: string }) {
  const [selectedDate, selectDate] = useState<string>()
  const buttons = useRef<Array<HTMLButtonElement | null>>([])
  const recorded = week.filter(day => day.meal_count > 0)
  const selected = week.find(day => day.consumed_local_date === selectedDate) ?? recorded.at(-1)
  const max = Math.max(...recorded.map(day => Number(day.totals.energy_kcal)), 1)
  const points = week.map((day, index) => ({
    x: 20 + index * 40, y: 81 - (Number(day.totals.energy_kcal) / max) * 68, day,
  }))
  // Gaps in the diary are unknown intake, not a line down to zero.
  const path = points.map(({ x, y, day }, index) => day.meal_count
    ? `${week[index - 1]?.meal_count ? 'L' : 'M'}${x} ${y}` : '').join(' ')

  return (
    <section aria-labelledby="weekly-trend-title" className="rounded-2xl border border-border/70 bg-card p-4">
      <div className="flex items-center justify-between gap-1">
        <h2 className="font-semibold" id="weekly-trend-title">本周趋势</h2>
        {selected && <span className="text-xs text-muted-foreground">已记录 {recorded.length} 天</span>}
      </div>
      {!selected ? <p className="mt-1 text-sm leading-6 text-muted-foreground">{today ? "本周还没有记录" : "近七日还没有记录"}，保存餐食后可查看摄入变化。</p> : (
        <>
          <p aria-live="polite" className="mt-1 text-[13px] text-primary tabular-nums">
            {selected.meal_count || Number(selected.totals.energy_kcal)
              ? `${label(selected)} · ${selected.meal_count} 餐`
              : `${formatDay(selected.consumed_local_date)} · ${today && selected.consumed_local_date > today ? '尚未到来' : '暂无记录'}`}
          </p>
          <div className="relative mt-3">
            <svg aria-label="近七日能量趋势" role="img" className="pointer-events-none absolute inset-x-0 top-0 z-10 h-24 w-full" viewBox="0 0 280 96" preserveAspectRatio="none">
              <g aria-hidden="true" className="stroke-border/80">{[13, 47, 81].map(y => <line key={y} x1="0" x2="280" y1={y} y2={y} strokeDasharray="3 4" />)}</g>
              <path className="fill-none stroke-primary" d={path} strokeWidth="2.5" strokeLinejoin="round" />
              {points.map(({ x, y, day }) => day.meal_count > 0 && (
                <g key={day.consumed_local_date}>
                  <line x1={x} y1={y} x2={x} y2="81" className="stroke-primary/15" strokeWidth="12" strokeLinecap="round" />
                  <circle className="fill-primary stroke-card" strokeWidth="2" cx={x} cy={y} r={day === selected ? 6 : 4.5} />
                </g>
              ))}
            </svg>
            <table aria-label="近七日能量数据表" className="w-full table-fixed text-center text-xs tabular-nums [overflow-wrap:anywhere] [&_td]:p-0">
              <thead>
                <tr>{week.map((day, index) => {
                  const date = day.consumed_local_date
                  return (
                    <th key={date} scope="col" className="p-0 font-medium">
                      <button type="button" className="flex h-32 w-full cursor-pointer items-end justify-center rounded-xl pb-2 text-muted-foreground transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring aria-pressed:bg-accent aria-pressed:font-bold aria-pressed:text-primary"
                        aria-pressed={selected === day} aria-label={day.meal_count || Number(day.totals.energy_kcal) ? label(day) : `${formatDay(date)} ${today && date > today ? '尚未到来' : '暂无记录'}`}
                        onClick={() => selectDate(date)} onFocus={() => selectDate(date)}
                        ref={element => { buttons.current[index] = element }}
                        onKeyDown={event => {
                          if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return
                          event.preventDefault()
                          buttons.current[(index + (event.key === 'ArrowRight' ? 1 : -1) + week.length) % week.length]?.focus()
                        }}>
                        {date === today ? '今天' : Number(date.slice(-2)) + '日'}
                      </button>
                    </th>
                  )
                })}</tr>
              </thead>
              <tbody>
                <tr>{week.map(day => <td key={day.consumed_local_date}>
                  {day.meal_count ? <span className="mt-2 block font-semibold">{Math.round(Number(day.totals.energy_kcal))}<span className="sr-only"> kcal</span></span> : <span className="mt-2 block text-muted-foreground">—</span>}
                </td>)}</tr>
                <tr>{week.map(day => <td className="text-muted-foreground" key={day.consumed_local_date}>{day.meal_count ? `${day.meal_count}餐` : <span className="sr-only">无记录</span>}</td>)}</tr>
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
