import { CircleAlert, RotateCw } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { formatNutrition } from '../format'
import type { WeeklyReviewResponse } from '../api/weeklyReview'

const dateFormatter = new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric' })
const disclaimer = '仅基于已记录数据，供一般饮食参考，不构成医疗建议。'

export function WeeklyReview({ review, onRefresh, isRefreshing }: { review: WeeklyReviewResponse; onRefresh: () => void; isRefreshing: boolean }) {
  const range = `${dateFormatter.format(new Date(`${review.week_start}T00:00:00`))}—${dateFormatter.format(new Date(`${review.week_end}T00:00:00`))}`
  return (
    <section aria-labelledby="weekly-review-title" className="space-y-3 rounded-2xl border border-border/70 bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-x-2">
        <h2 className="font-semibold" id="weekly-review-title">周复盘</h2>
        <p className="text-xs text-muted-foreground">{range}</p>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 rounded-xl bg-accent/70 px-3 py-2.5 tabular-nums">
        <p className="text-[13px]">已记录 {review.coverage_days} 天 · {review.meal_count} 餐</p>
        <p className="text-sm text-primary"><strong className="text-lg">{formatNutrition(review.totals.energy_kcal)}</strong> kcal</p>
      </div>
      <ReviewState review={review} onRefresh={onRefresh} isRefreshing={isRefreshing} />
    </section>
  )
}

function ReviewState({ review, onRefresh, isRefreshing }: { review: WeeklyReviewResponse; onRefresh: () => void; isRefreshing: boolean }) {
  if (review.status === 'success') return <div aria-live="polite" className="space-y-3"><ul aria-label="一般饮食参考" className="list-disc space-y-2 pl-5 text-sm leading-6">{review.suggestions.map((suggestion) => <li key={suggestion}>{suggestion}</li>)}</ul><p className="text-sm text-muted-foreground">{disclaimer}</p></div>
  if (review.status === 'insufficient_coverage') return <p className="text-[13px] leading-5 text-muted-foreground">记录仍不足以生成建议。继续记录后再来看看吧。</p>
  if (review.status === 'safety_abstain') return <Alert><CircleAlert aria-hidden="true" /><AlertTitle>暂不提供本周建议</AlertTitle><AlertDescription>当前只展示已记录的客观汇总，不生成饮食建议。</AlertDescription></Alert>
  return <Alert variant="destructive"><CircleAlert aria-hidden="true" /><AlertTitle>暂时无法生成周复盘</AlertTitle><AlertDescription className="space-y-3"><p>请检查网络后重新生成。</p><Button className="h-11 w-full" disabled={isRefreshing} onClick={onRefresh} type="button" variant="outline"><RotateCw aria-hidden="true" />{isRefreshing ? '正在重新生成…' : '重新生成'}</Button></AlertDescription></Alert>
}
