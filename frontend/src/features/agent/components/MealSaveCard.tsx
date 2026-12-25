import { useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronRight, CircleCheck, Clock3 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useWatch, type UseFormReturn } from 'react-hook-form'

import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { localMealTime, mealSlotLabels, type MealMetadataForm } from '@/features/records/api/client'

type SaveProps = {
  form: UseFormReturn<MealMetadataForm>
  recordId?: string
  saving: boolean
  disabled: boolean
  error: string
  onSave: (values: MealMetadataForm) => Promise<void>
}

function mealTimeLabel(value: string) {
  if (!value) return '请选择时间'
  const [date, time] = value.split('T')
  const today = localMealTime().slice(0, 10)
  const day = date === today ? '今天' : date.slice(0, 4) === today.slice(0, 4) ? date.slice(5).replace('-', '/') : date.replaceAll('-', '/')
  return `${day} ${time}`
}

export function MealSaveCard({ form, recordId, saving, disabled, error, onSave }: SaveProps) {
  const [expanded, setExpanded] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)
  useEffect(() => {
    if (expanded) formRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [expanded])
  const [slot, time] = useWatch({ control: form.control, name: ['mealSlot', 'consumedAt'] })
  const timeError = form.formState.errors.consumedAt?.message
  if (recordId) return (
    <Card aria-label="保存餐食记录" className="border-primary/15 bg-accent/50 py-2 shadow-none">
      <CardContent className="flex items-center justify-between gap-2">
        <p role="status" className="flex items-center gap-2 font-medium text-primary">
          <CircleCheck aria-hidden="true" className="size-5" />已保存
        </p>
        <Link className="inline-flex min-h-11 items-center gap-1 rounded-lg px-2 font-medium text-primary hover:bg-primary/10 focus-visible:ring-2 focus-visible:ring-ring" to={`/app/records/${recordId}`}>
          查看记录<ChevronRight aria-hidden="true" className="size-4" />
        </Link>
      </CardContent>
    </Card>
  )

  return (
    <Card aria-label="保存餐食记录" className="pt-2">
      <CardContent>
        <form ref={formRef} className="scroll-mb-5 space-y-3" onSubmit={form.handleSubmit(onSave, () => setExpanded(true))} noValidate>
          <button type="button" aria-expanded={expanded} aria-controls="meal-metadata" disabled={disabled}
            className="flex min-h-11 w-full items-center gap-2 rounded-lg text-left focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => setExpanded(!expanded)}>
            <Clock3 aria-hidden="true" className="size-[18px] shrink-0 text-primary" />
            <span className="shrink-0 text-[15px] font-semibold">{mealSlotLabels[slot]}</span>
            <span className="tabular-nums text-muted-foreground">{mealTimeLabel(time)}</span>
            <span className="ml-auto inline-flex shrink-0 items-center gap-1 font-medium text-primary">
              {expanded ? '收起' : '调整'}
              <ChevronDown aria-hidden="true" className={expanded ? 'size-4 rotate-180' : 'size-4'} />
            </span>
          </button>
          <fieldset id="meal-metadata" hidden={!expanded} disabled={disabled} className="min-w-0 space-y-3 border-t pt-3">
            <div className="grid grid-cols-4 gap-1 rounded-xl bg-muted p-1" role="radiogroup" aria-label="餐次">
              {Object.entries(mealSlotLabels).map(([value, label]) => (
                <label key={value} className="relative flex min-h-11 cursor-pointer items-center justify-center rounded-lg font-medium has-checked:bg-card has-checked:text-primary has-checked:shadow-sm has-focus-visible:ring-2 has-focus-visible:ring-ring">
                  <input type="radio" className="absolute inset-0 size-full cursor-pointer opacity-0" value={value} {...form.register('mealSlot')} />
                  {label}
                </label>
              ))}
            </div>
            <div className="space-y-2">
              <Label htmlFor="save-consumed-at">用餐时间</Label>
              <Input id="save-consumed-at" type="datetime-local" className="block max-w-full appearance-none" max={localMealTime()}
                {...form.register('consumedAt')} aria-invalid={Boolean(timeError)} aria-describedby="save-time-help" />
              <p id="save-time-help" className="text-[13px] text-muted-foreground">按当前设备的本地时间记录</p>
            </div>
          </fieldset>
          {timeError && <p className="text-sm text-destructive" role="alert">{timeError}</p>}
          {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
          <Button className="h-12 w-full text-base font-semibold" disabled={disabled} type="submit">
            {saving ? '正在保存…' : '确认并保存'}
          </Button>
        </form>
      </CardContent>
    </Card>
  )
}
