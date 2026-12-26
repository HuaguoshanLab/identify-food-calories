import { useState, type FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Check, CircleCheck, ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'

import { useAuth } from '@/auth/useAuth'
import { AlertDialog, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { confirmPlanMeal, deleteMealRecord, localMealTime, mealMetadataFormSchema, PlanRecordChangedError } from '@/features/records/api/client'
import { routePaths } from '@/routePaths'
import { planArchiveKeys, type RecordedPlanMeal, type TodayPlan } from '../api/archive'
import type { PlanMeal } from '../api/report'
import { formatPlanNumber, slotLabels } from '../format'
import { MealDishNames } from './MealDishNames'

type Props = {
  planId: string
  version: number
  meal: PlanMeal
  recorded?: RecordedPlanMeal
  disabled: boolean
}

type Draft = { grams: string; time: string; commandKey: string; existing?: RecordedPlanMeal }

export function PlanMealRecordAction({ planId, version, meal, recorded, disabled }: Props) {
  const { request } = useAuth()
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState<Draft>()
  const [error, setError] = useState('')
  const label = slotLabels[meal.slot]
  const name = meal.items?.map(item => item.display_name).join('、') || meal.display_name
  const existing = draft?.existing
  const older = recorded && recorded.version !== version && recorded.name !== name
  const action = recorded ? (older ? '已记录其他餐食' : '已记录') : '我吃了'

  const mutation = useMutation({
    mutationFn: async (values: Draft) => {
      if (values.existing) {
        await deleteMealRecord(request, values.existing.record_id)
        return
      }
      const saved = await confirmPlanMeal(request, {
        planId, version, slot: meal.slot, grams: values.grams,
        consumedAt: new Date(values.time).toISOString(), commandKey: values.commandKey,
      })
      return {
        record_id: saved.id, slot: meal.slot, version, name: saved.items[0].display_name,
        grams: saved.items[0].grams, energy_kcal: saved.energy_kcal, consumed_at: saved.consumed_at,
      }
    },
    onSuccess: (result) => {
      queryClient.setQueryData<TodayPlan>(planArchiveKeys.today, current => {
        if (current?.plan?.id !== planId) return current
        const others = current.recorded_meals.filter(item => item.slot !== meal.slot)
        return { ...current, recorded_meals: result ? [...others, result] : others }
      })
      setDraft(undefined)
    },
    onError: (failure) => {
      setError(failure instanceof PlanRecordChangedError ? '计划或记录已更新，请关闭后重新查看。' : '未能确认操作结果，请检查记录后重试。')
    },
    onSettled: () => Promise.all([
      queryClient.invalidateQueries({ queryKey: planArchiveKeys.today }),
      queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
    ]),
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!draft || mutation.isPending) return
    if (!existing) {
      if (!/^\d+(\.\d{1,3})?$/.test(draft.grams) || Number(draft.grams) <= 0 || Number(draft.grams) > 2000) {
        setError('份量需大于 0 且不超过 2000 克，最多三位小数。')
        return
      }
      if (!mealMetadataFormSchema.safeParse({ mealSlot: meal.slot, consumedAt: draft.time }).success) {
        setError('请选择有效的当前或过去用餐时间。')
        return
      }
    }
    setError('')
    mutation.mutate(draft)
  }

  return <AlertDialog open={Boolean(draft)} onOpenChange={open => {
    if (mutation.isPending) return
    setError('')
    setDraft(open ? {
      grams: String(Number(meal.portion_grams)), time: localMealTime(),
      commandKey: `plan-${crypto.randomUUID()}`, existing: recorded,
    } : undefined)
  }}>
    <AlertDialogTrigger render={<Button type="button" variant="ghost" />} disabled={disabled || mutation.isPending}
      aria-label={`${label}，${action}`} className="h-auto min-h-11 max-w-full px-0 py-0 text-[13px] text-primary hover:bg-transparent focus-visible:ring-offset-1">
      <span className={`inline-flex min-h-8 items-center justify-center gap-1 rounded-md py-1 leading-5 whitespace-normal transition-colors ${recorded
        ? 'max-w-22 font-semibold group-hover/button:underline'
        : 'bg-accent px-2 group-hover/button:bg-primary group-hover/button:text-primary-foreground group-active/button:bg-primary group-active/button:text-primary-foreground'}`}>
        {recorded ? <CircleCheck aria-hidden="true" /> : <Check aria-hidden="true" />}{action}
      </span>
    </AlertDialogTrigger>
    {draft && <AlertDialogContent className="gap-3 rounded-2xl p-5">
      <AlertDialogTitle className="text-lg">{existing ? `${label}已记录` : `记录${label}`}</AlertDialogTitle>
      <AlertDialogDescription className="rounded-xl bg-accent/60 p-3 text-sm">
        <MealDishNames slot={meal.slot} name={existing?.name ?? name} />
        <span className="mt-2 block tabular-nums text-muted-foreground">
          {existing ? `第 ${existing.version} 版 · ${Number(existing.grams)}g · ${formatPlanNumber(existing.energy_kcal)} kcal`
            : `计划份量 ${Number(meal.portion_grams)}g · ${formatPlanNumber(meal.nutrients.energy_kcal)} kcal`}
        </span>
      </AlertDialogDescription>
      <form className="min-w-0 space-y-4" onSubmit={submit} noValidate>
        {existing ? <div>
          <Link className="flex min-h-11 items-center justify-between rounded-lg text-sm font-medium text-primary" to={`${routePaths.records}/${existing.record_id}`}>
            查看记录<ChevronRight className="size-4" aria-hidden="true" />
          </Link>
          <p className="text-sm text-muted-foreground">撤销会删除这条饮食记录，并更新摄入统计。</p>
        </div> : <>
          <div className="space-y-2">
            <Label htmlFor="plan-grams">实际份量（克）</Label>
            <Input id="plan-grams" inputMode="decimal" value={draft.grams} disabled={mutation.isPending}
              onChange={event => { setDraft({ ...draft, grams: event.target.value }); setError('') }} />
            <p className="text-xs text-muted-foreground">按实际份量换算热量和营养，原计划保持不变。</p>
          </div>
          <div className="min-w-0 space-y-2">
            <Label htmlFor="plan-consumed-at">用餐时间</Label>
            <Input id="plan-consumed-at" type="datetime-local" max={localMealTime()} value={draft.time} disabled={mutation.isPending}
              onChange={event => { setDraft({ ...draft, time: event.target.value }); setError('') }} />
          </div>
        </>}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <div className="grid grid-cols-2 gap-3">
          <Button type="button" variant="outline" disabled={mutation.isPending} onClick={() => setDraft(undefined)}>{existing ? '关闭' : '取消'}</Button>
          <Button type="submit" variant={existing ? 'destructive' : 'default'} disabled={mutation.isPending}>
            {mutation.isPending ? '处理中…' : existing ? '撤销记录' : '确认记录'}
          </Button>
        </div>
      </form>
    </AlertDialogContent>}
  </AlertDialog>
}
