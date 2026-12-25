import { Sunrise, Sun, Moon, Apple, RefreshCw } from 'lucide-react'
import type { ReactNode } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { formatPlanNumber, slotLabels } from '../format'
import type { PlanMeal, PlanMealAdjustment } from './PlanPage'

const roleLabels = { staple: '主食', protein: '蛋白质菜', vegetable: '蔬菜' } as const

function portionLabel(grams: string, description: string) {
  const weight = `${formatPlanNumber(grams)}g`
  const repeated = description.trim().match(/^(\d+(?:\.\d+)?)\s*(?:g|克)$/i)
  if (!description.trim() || (repeated && Number(repeated[1]) === Number(grams))) return weight
  return `${weight} · ${description}`
}

function mealChange(meal: PlanMeal, previous: PlanMeal) {
  const current = meal.items?.length ? meal.items : [meal]
  const prior = previous.items?.length ? previous.items : [previous]
  const names = prior.map(item => item.display_name).join('、')
  if (current.map(item => item.display_name).join('、') !== names) {
    return { label: '已更换', before: names }
  }
  if (current.some((item, i) => Number(item.portion_grams) !== Number(prior[i]?.portion_grams))) {
    return { label: '份量调整', before: prior.map(item => portionLabel(item.portion_grams, item.portion_description)).join('、') }
  }
  const tags = (items: typeof current) => items.map(item => [...item.method_tags, ...item.flavour_tags].sort().join('、')).join(' / ')
  if (tags(current) !== tags(prior)) return { label: '做法或口味调整', before: tags(prior) || '未标注' }
  if (Number(meal.nutrients.energy_kcal) !== Number(previous.nutrients.energy_kcal)) {
    return { label: '热量调整', before: `${formatPlanNumber(previous.nutrients.energy_kcal)} kcal` }
  }
  const macros = (item: PlanMeal) => [item.nutrients.protein_g, item.nutrients.fat_g, item.nutrients.carbohydrate_g].map(Number)
  if (macros(meal).some((value, i) => value !== macros(previous)[i])) {
    const [protein, fat, carbs] = macros(previous)
    return { label: '营养调整', before: `蛋白质 ${protein}g、脂肪 ${fat}g、碳水 ${carbs}g` }
  }
  return { label: '沿用上版', before: '' }
}

type MealCardProps = {
  recordAction?: ReactNode
  previous?: PlanMeal
  meal: PlanMeal
  adjustment?: PlanMealAdjustment
  onSwap?: () => void
  busy?: boolean
  children?: ReactNode
}

export function MealCard({ meal, previous, recordAction, adjustment, onSwap, busy, children }: MealCardProps) {
  const SlotIcon = { breakfast: Sunrise, lunch: Sun, dinner: Moon, snack: Apple }[meal.slot]
  const entries = meal.items?.length ? meal.items : [meal]
  const change = previous && mealChange(meal, previous)
  const expanded = Boolean(children)

  return (
    <Card className={`gap-2 pt-2 pb-3 ${expanded ? 'border-primary/50' : ''}`} aria-labelledby={`meal-${meal.slot}-title`}>
      <CardHeader className="flex min-h-11 flex-wrap items-center gap-x-2 gap-y-1">
        <SlotIcon aria-hidden="true" className="size-5 text-primary" />
        <h3 className="text-base font-semibold" id={`meal-${meal.slot}-title`} tabIndex={-1}>{slotLabels[meal.slot]}</h3>
        <p className="text-[13px] tabular-nums text-muted-foreground">合计 {formatPlanNumber(meal.nutrients.energy_kcal)} kcal</p>
        {change && <span className={`ml-auto rounded-full px-2 py-1 text-xs ${change.before ? 'bg-accent text-primary' : 'text-muted-foreground'}`}>{change.label}</span>}
        {onSwap && (
          <Button aria-expanded={expanded} aria-label={expanded ? '取消换餐' : `换一换${slotLabels[meal.slot]}`}
            className="-mr-2 ml-auto h-11 gap-1 px-2 text-primary" disabled={busy} onClick={onSwap} type="button" variant="ghost">
            {!expanded && <RefreshCw aria-hidden="true" className="size-3.5" />}{expanded ? '取消' : '换一换'}
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="divide-y divide-border/60">
          {entries.map((entry, index) => {
            const tags = [...new Set([...entry.method_tags, ...entry.flavour_tags])]
            return (
              <div key={index} className="space-y-1.5 py-2 first:pt-0 last:pb-0">
                <div className="flex items-start justify-between gap-3">
                  <p className="min-w-0 text-[15px] font-semibold leading-6 [overflow-wrap:anywhere]">{entry.display_name}</p>
                  <p className="max-w-[46%] shrink-0 text-right text-sm leading-6 tabular-nums text-muted-foreground [overflow-wrap:anywhere]">
                    {portionLabel(entry.portion_grams, entry.portion_description)}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground empty:hidden">
                  {'meal_role' in entry && <span>{roleLabels[entry.meal_role]}</span>}
                  {tags.length > 0 && <div aria-label="烹饪与口味标签" className="flex min-w-0 flex-wrap gap-1.5">
                    {tags.map(tag => <span key={tag} className="max-w-full rounded-md bg-muted px-2 py-1 [overflow-wrap:anywhere]">{tag}</span>)}
                  </div>}
                  {meal.items?.length ? <span className="ml-auto tabular-nums">{formatPlanNumber(entry.nutrients.energy_kcal)} kcal</span> : null}
                  {index === entries.length - 1 && recordAction}
                </div>
              </div>
            )
          })}
        </div>
        {change?.before && <p className="border-t border-border/60 pt-2 text-[13px] leading-5 text-muted-foreground [overflow-wrap:anywhere]">上一版 · {change.before}</p>}
        {adjustment && (
          <div className="space-y-1 rounded-xl bg-accent/60 p-3 text-[13px] leading-5 text-accent-foreground [overflow-wrap:anywhere]">
            <Badge>已调整</Badge>
            <p>已替换：{adjustment.previousName}</p>
            <p>已满足：{adjustment.matchedConstraint}</p>
            <p>全天营养：{adjustment.rangeStatus}</p>
          </div>
        )}
        {children}
      </CardContent>
    </Card>
  )
}
