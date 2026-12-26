import { Sunrise, Sun, MoonStar, Apple, ArrowLeftRight, ChefHat, ChevronDown, X } from 'lucide-react'
import { useRef, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { formatPlanNumber, slotLabels, splitMealName } from '../format'
import { MealDishNames } from './MealDishNames'
import type { PlanMeal, PlanMealAdjustment } from './PlanPage'

const roleLabels = { staple: '主食', protein: '蛋白质菜', vegetable: '蔬菜' } as const
const mealIcons = {
  breakfast: { icon: Sunrise, color: 'bg-warning/10 text-warning' },
  lunch: { icon: Sun, color: 'bg-accent text-primary' },
  dinner: { icon: MoonStar, color: 'bg-info/10 text-info' },
  snack: { icon: Apple, color: 'bg-accent text-primary' },
}

function hasPortionNote({ portion_grams, portion_description }: MenuEntry) {
  const note = portion_description.trim()
  const repeated = note.match(/^(\d+(?:\.\d+)?)\s*(?:g|克)$/i)
  return note !== '' && (!repeated || Number(repeated[1]) !== Number(portion_grams))
}

function portionLabel(entry: MenuEntry) {
  const weight = `${formatPlanNumber(entry.portion_grams)}g`
  return hasPortionNote(entry) ? `${weight} · ${entry.portion_description}` : weight
}

function mealChange(meal: PlanMeal, previous: PlanMeal) {
  const current = meal.items?.length ? meal.items : [meal]
  const prior = previous.items?.length ? previous.items : [previous]
  const names = prior.map(item => item.display_name).join('、')
  if (current.map(item => item.display_name).join('、') !== names) {
    return { label: '已更换', before: splitMealName(names).join('\n') }
  }
  if (current.some((item, i) => Number(item.portion_grams) !== Number(prior[i]?.portion_grams))) {
    return { label: '份量调整', before: prior.map(portionLabel).join('、') }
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

export function MealMenu({ children }: { children: ReactNode }) {
  return (
    <div className="@container">
      {children}
    </div>
  )
}

type MenuEntry = PlanMeal | NonNullable<PlanMeal['items']>[number]

function MealEntry({ slot, entry }: { slot: PlanMeal['slot']; entry: MenuEntry }) {
  const item = 'meal_role' in entry ? entry : undefined
  return (
    <div className="flex items-start justify-between gap-2 py-1.5 first:pt-0 last:pb-0 [overflow-wrap:anywhere]">
      <div className="min-w-0">
        <MealDishNames slot={slot} name={entry.display_name} illustrated />
        {item && (
          <p className="flex flex-wrap gap-x-2 pl-14 text-xs leading-5 text-muted-foreground tabular-nums @max-[19rem]:pl-13">
            <span>{roleLabels[item.meal_role]}</span>
            <span>{portionLabel(item)}</span>
          </p>
        )}
      </div>
      {item && <span className="shrink-0 text-[13px] font-medium leading-10 tabular-nums">{formatPlanNumber(item.nutrients.energy_kcal)} kcal</span>}
    </div>
  )
}

function MealNotes({ entries, slot }: { entries: MenuEntry[]; slot: PlanMeal['slot'] }) {
  const notes = entries.filter(entry => entry.method_tags.length || entry.flavour_tags.length)
  if (!notes.length) return null
  return (
    <details className="group/notes col-span-full row-start-3 min-w-0">
      <summary aria-label={`${slotLabels[slot]}的做法与口味`}
        className="flex min-h-11 w-fit cursor-pointer list-none items-center gap-1.5 rounded-md text-[13px] text-muted-foreground transition-colors hover:text-primary group-open/notes:text-primary [&::-webkit-details-marker]:hidden">
        <ChefHat aria-hidden="true" className="size-4" />
        做法与口味
        <ChevronDown aria-hidden="true" className="size-3.5 transition-transform group-open/notes:rotate-180" />
      </summary>
      <div aria-label="烹饪与口味标签" className="space-y-2 border-l-2 border-primary/25 pl-3 text-[13px] leading-5 [overflow-wrap:anywhere]">
        {notes.map(entry => {
          const role = 'meal_role' in entry ? entry.meal_role : undefined
          const methods = [...new Set(entry.method_tags)]
          const flavours = [...new Set(entry.flavour_tags)].filter(tag => !methods.includes(tag))
          return (
            <div key={role ?? slot}>
              {role && <p className="font-medium">{roleLabels[role]} · {splitMealName(entry.display_name).join('、')}</p>}
              <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
                {methods.length > 0 && <><dt className="text-muted-foreground">做法</dt><dd>{methods.join('、')}</dd></>}
                {flavours.length > 0 && <><dt className="text-muted-foreground">口味</dt><dd>{flavours.join('、')}</dd></>}
              </dl>
            </div>
          )
        })}
      </div>
    </details>
  )
}

export function MealCard({ meal, previous, recordAction, adjustment, onSwap, busy, children }: MealCardProps) {
  const { icon: SlotIcon, color } = mealIcons[meal.slot]
  const entries = meal.items?.length ? meal.items : [meal]
  const change = previous && mealChange(meal, previous)
  const expanded = Boolean(children)
  const trigger = useRef<HTMLButtonElement>(null)
  const panelId = `meal-${meal.slot}-swap`

  return (
    <Card className="relative grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-0 overflow-visible rounded-none border-0 bg-transparent py-0 pr-1 pb-2 pl-12 shadow-none before:absolute before:top-12 before:bottom-0 before:left-4.5 @max-[19rem]:before:left-4 before:w-px before:bg-border last:pb-2 last:before:hidden @max-[21rem]:pl-11 @max-[19rem]:gap-x-1.5 @max-[19rem]:pl-10"
      aria-labelledby={`meal-${meal.slot}-title`}
      onKeyDown={event => {
        if (event.key !== 'Escape' || event.nativeEvent.isComposing || !expanded || busy || !onSwap) return
        event.preventDefault()
        onSwap()
        trigger.current?.focus()
      }}>
      <div role="group" aria-label={`${slotLabels[meal.slot]}合计`} className="contents">
        <div className="col-span-full flex min-h-11 items-center gap-2 @max-[19rem]:gap-1.5">
          <h3 className="shrink-0 text-lg font-semibold @max-[19rem]:text-base" id={`meal-${meal.slot}-title`} tabIndex={-1}>
            <span className={`absolute top-1 left-0 grid size-9 place-items-center rounded-full @max-[19rem]:top-1.5 @max-[19rem]:size-8 ${color}`}>
              <SlotIcon aria-hidden="true" className="size-5" />
            </span>
            {slotLabels[meal.slot]}
          </h3>
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 py-1 text-[13px] leading-5 text-muted-foreground tabular-nums [overflow-wrap:anywhere] @max-[19rem]:gap-x-1.5 @max-[19rem]:text-xs">
            <p className="font-medium">合计 {formatPlanNumber(meal.nutrients.energy_kcal)} kcal</p>
            <p className={hasPortionNote(meal) ? 'basis-full' : 'border-l border-input pl-2 leading-none @max-[19rem]:pl-1.5'}>{portionLabel(meal)}</p>
          </div>
          {change && <span className={`ml-auto max-w-[40%] shrink-0 text-right text-[13px] ${change.before ? 'font-medium text-primary' : 'text-muted-foreground'}`}>{change.label}</span>}
          {onSwap && (
            <Button ref={trigger} aria-controls={expanded ? panelId : undefined} aria-expanded={expanded}
              aria-label={expanded ? '取消换餐' : `换一换${slotLabels[meal.slot]}`}
              className="-mr-2 ml-auto h-11 gap-1.5 px-2 text-[13px] text-muted-foreground hover:text-primary aria-expanded:text-primary @max-[19rem]:text-xs"
              disabled={busy} onClick={onSwap} type="button" variant="ghost">
              {expanded ? <X aria-hidden="true" className="size-4" /> : <ArrowLeftRight aria-hidden="true" className="size-3.5 @max-[19rem]:hidden" />}
              {expanded ? '取消' : '换一换'}
            </Button>
          )}
        </div>
        {recordAction && (
          <div className="z-10 col-start-2 row-start-3 self-start justify-self-end">
            {recordAction}
          </div>
        )}
      </div>
      <div className="col-span-full row-start-2 my-1 min-w-0 divide-y divide-border/70 rounded-xl border border-border/50 bg-card px-3 py-1.5 @max-[19rem]:px-2">
        {entries.map(entry => (
          <MealEntry key={'meal_role' in entry ? entry.meal_role : meal.slot} slot={meal.slot} entry={entry} />
        ))}
      </div>
      <MealNotes entries={entries} slot={meal.slot} />
      {change?.before && <p className="col-span-full mt-3 border-t border-dashed pt-2 pl-[3.85em] -indent-[3.85em] text-[13px] leading-5 whitespace-pre-line text-muted-foreground [overflow-wrap:anywhere]">上一版 · {change.before}</p>}
      {adjustment && (
        <div className="col-span-full mt-3 space-y-1 rounded-xl bg-accent/60 p-3 text-[13px] leading-5 text-accent-foreground [overflow-wrap:anywhere]">
          <p className="font-semibold">已调整</p>
          <p className="pl-[4em] -indent-[4em] whitespace-pre-line">已替换：{splitMealName(adjustment.previousName).join('\n')}</p>
          <p>已满足：{adjustment.matchedConstraint}</p>
          <p>全天营养：{adjustment.rangeStatus}</p>
        </div>
      )}
      {expanded && <div id={panelId} className="col-span-full mt-3 @max-[21rem]:-ml-11 @max-[19rem]:-ml-10">{children}</div>}
    </Card>
  )
}
