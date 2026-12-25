import { useEffect, useRef, useState } from 'react'
import { ChevronRight, Pencil, SlidersHorizontal, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useForm, type UseFormRegisterReturn } from 'react-hook-form'

import { MealIllustration } from '@/components/MealIllustration'
import { useAuth } from '@/auth/useAuth'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { deletePlanningProfile, getPlanningProfile, PlanningApiError, planningProfileQueryKey, planningProfileWriteSchema, replacePlanningProfile, type PlanningProfileWrite } from '../api/profile'
import { planningProfileInputSchema, type PlanningProfile } from '../api/schemas'

const activityLabels: Record<PlanningProfile['activity_level'], string> = {
  sedentary: '久坐',
  light: '轻度活动',
  moderate: '中度活动',
  high: '高度活动',
  very_high: '非常高活动量',
}

const goalLabels: Record<PlanningProfile['goal'], string> = {
  maintain: '维持体重',
  loss: '减重',
  gain: '增重',
}

const speedLabels: Record<PlanningProfile['goal_speed'], string> = {
  maintain: '维持',
  gradual_loss: '循序渐进减重',
  gradual_gain: '循序渐进增重',
}

function toFormValues(profile: PlanningProfile): PlanningProfileWrite {
  return {
    height_cm: String(Number(profile.height_cm)),
    weight_kg: String(Number(profile.weight_kg)),
    age_years: profile.age_years,
    formula_variant: profile.formula_variant,
    activity_level: profile.activity_level,
    goal: profile.goal,
    goal_speed: profile.goal_speed,
  }
}

const speedByGoal: Record<PlanningProfile['goal'], PlanningProfile['goal_speed']> = {
  maintain: 'maintain', loss: 'gradual_loss', gain: 'gradual_gain',
}

// Reuse the planning bounds while requiring the three values for a saved profile.
const editSchema = planningProfileWriteSchema.extend({
  height_cm: planningProfileInputSchema.shape.height_cm.unwrap(),
  weight_kg: planningProfileInputSchema.shape.weight_kg.unwrap(),
  age_years: planningProfileInputSchema.shape.age_years.unwrap(),
})

/**
 * This page owns only the minimal profile authority. Long-term preferences deliberately stay
 * behind the memory feature link so a second preference writer cannot silently diverge.
 */
export function PersonalProfilePage() {
  const { request } = useAuth()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const [pageError, setPageError] = useState('')
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const profileQuery = useQuery({ queryKey: planningProfileQueryKey, queryFn: () => getPlanningProfile(request) })
  const profile = profileQuery.data
  const heading = useRef<HTMLHeadingElement>(null)
  const wasEditing = useRef(false)
  useEffect(() => {
    if (editing !== wasEditing.current) {
      wasEditing.current = editing
      heading.current?.focus()
    }
  }, [editing])

  const updateMutation = useMutation({
    mutationFn: (payload: PlanningProfileWrite) => replacePlanningProfile(request, payload),
    onSuccess: (updated) => {
      queryClient.setQueryData(planningProfileQueryKey, updated)
      void queryClient.invalidateQueries({ queryKey: planningProfileQueryKey })
      setEditing(false)
      setPageError('')
      setFieldErrors({})
      setNotice('')
    },
    onError: (error) => {
      if (error instanceof PlanningApiError && Object.keys(error.fieldErrors).length > 0) {
        setFieldErrors(error.fieldErrors)
        setPageError('')
        return
      }
      setPageError(error instanceof PlanningApiError ? error.message : '保存个人资料失败，请稍后重试。')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: () => deletePlanningProfile(request),
    onSuccess: () => {
      queryClient.setQueryData(planningProfileQueryKey, null)
      void queryClient.invalidateQueries({ queryKey: planningProfileQueryKey })
      void queryClient.invalidateQueries({ queryKey: ['diet-planning'] })
      setDeleteOpen(false)
      setEditing(false)
      setPageError('')
      setFieldErrors({})
      setNotice('个人资料已删除。后续计划不会再读取这些资料。')
    },
    onError: (error) => {
      setDeleteOpen(false)
      setPageError(error instanceof PlanningApiError ? error.message : '删除个人资料失败，请稍后重试。')
    },
  })

  useEffect(() => {
    if (profile !== null || !notice.startsWith('个人资料已删除')) return
    document.querySelector<HTMLHeadingElement>('h1')?.focus()
  }, [notice, profile])

  if (profileQuery.isLoading) return <p className="text-sm text-muted-foreground">正在读取个人资料…</p>
  if (profileQuery.isError) return <ProfileError message="暂时无法读取个人资料，请稍后重试。" onRetry={() => void profileQuery.refetch()} />
  if (!profile && !editing) return <ProfileEmpty notice={notice} onCreate={() => { setNotice(''); setEditing(true) }} />

  return (
    <section className="space-y-4" aria-labelledby="personal-profile-content-title">
      <h2 ref={heading} tabIndex={-1} className="text-lg font-semibold outline-none" id="personal-profile-content-title">身体资料与目标</h2>
      {notice ? <p aria-live="polite" className="text-sm text-muted-foreground">{notice}</p> : null}
      {pageError ? <Alert variant="destructive"><AlertDescription>{pageError}</AlertDescription></Alert> : null}
      {editing
        ? <ProfileEditForm fieldErrors={fieldErrors} initialValues={profile ? toFormValues(profile) : {}} isSaving={updateMutation.isPending} onCancel={() => { setEditing(false); setPageError(''); setFieldErrors({}) }} onSave={(payload) => { setFieldErrors({}); updateMutation.mutate(payload) }} />
        : <ProfileView profile={profile!} onDelete={() => setDeleteOpen(true)} onEdit={() => { setPageError(''); setFieldErrors({}); setEditing(true) }} />}
      <AlertDialog onOpenChange={setDeleteOpen} open={deleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>删除个人资料？</AlertDialogTitle>
            <AlertDialogDescription>删除个人资料后，后续计划将不再读取这些身体资料和目标。此操作无法撤销。</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleteMutation.isPending}>取消</AlertDialogCancel>
            <AlertDialogAction disabled={deleteMutation.isPending} onClick={() => deleteMutation.mutate()} variant="destructive">确认删除</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  )
}

function ProfileView({ onDelete, onEdit, profile }: { onDelete: () => void; onEdit: () => void; profile: PlanningProfile }) {
  const metrics = [
    ['身高', `${Number(profile.height_cm)} cm`],
    ['体重', `${Number(profile.weight_kg)} kg`],
    ['年龄', `${profile.age_years} 岁`],
  ]
  const settings = [
    ['日常活动', activityLabels[profile.activity_level]],
    ['目标速度', speedLabels[profile.goal_speed]],
    ['估算参数', profile.formula_variant === 'mifflin_st_jeor_male' ? '男性参数' : '女性参数'],
  ]
  return (
    <>
      <div className="rounded-2xl bg-accent px-4 pt-2 pb-4">
        <div className="flex items-center justify-between gap-2">
          <p className="text-xl font-semibold"><span className="sr-only">目标</span>{goalLabels[profile.goal]}</p>
          <Button aria-label="编辑个人资料" className="-mr-2 px-2 text-primary hover:bg-primary/10" onClick={onEdit} variant="ghost">
            <Pencil aria-hidden="true" />编辑
          </Button>
        </div>
        <dl className="mt-2 grid grid-cols-3 gap-2 border-t border-primary/15 pt-3">
          {metrics.map(([label, value]) => <div key={label}>
            <dt className="text-[13px] text-muted-foreground">{label}</dt>
            <dd className="mt-1 text-[15px] font-semibold tabular-nums">{value}</dd>
          </div>)}
        </dl>
      </div>
      <dl className="divide-y divide-border/60 rounded-2xl border border-border/70 bg-card px-4">
        {settings.map(([label, value]) => <div key={label} className="flex min-h-12 items-center justify-between gap-3 py-3 text-sm">
          <dt className="text-muted-foreground">{label}</dt><dd className="font-medium">{value}</dd>
        </div>)}
      </dl>
      <PreferenceLink />
      <Button className="w-full text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={onDelete} variant="ghost">
        <Trash2 aria-hidden="true" />删除个人资料
      </Button>
    </>
  )
}

function PreferenceLink() {
  return (
    <Link className="flex min-h-14 items-center gap-2 rounded-2xl border border-border/70 bg-card px-4 text-sm font-medium transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring" to="/app/me/memories">
      <SlidersHorizontal className="size-4 text-primary" aria-hidden="true" />管理饮食偏好
      <ChevronRight className="ml-auto size-4 text-muted-foreground" aria-hidden="true" />
    </Link>
  )
}

function ProfileEmpty({ notice, onCreate }: { notice: string; onCreate: () => void }) {
  return (
    <section className="space-y-4">
      {notice && <p role="status" className="text-sm text-muted-foreground">{notice}</p>}
      <div className="rounded-2xl border border-border/70 bg-card p-5 text-center">
        <MealIllustration className="mx-auto w-40" />
        <h2 className="mt-2 text-lg font-semibold">还没有保存个人资料</h2>
        <p className="mt-2 text-sm leading-6 text-muted-foreground">在这里填写身体资料和目标，保存后即可用于生成餐单。</p>
        <Button className="mt-5 w-full" onClick={onCreate}>填写身体资料与目标</Button>
      </div>
      <PreferenceLink />
    </section>
  )
}

function ProfileError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return <Alert variant="destructive"><AlertDescription>{message}</AlertDescription><Button className="mt-3 h-11" onClick={onRetry} type="button" variant="outline">重新尝试</Button></Alert>
}

const measurements = [
  ['height_cm', '身高', 'cm', 100, 250],
  ['weight_kg', '体重', 'kg', 20, 350],
  ['age_years', '年龄', '岁', 1, 130],
] as const

const messages: Record<keyof PlanningProfileWrite, string> = {
  height_cm: '身高请填 100–250 cm，最多两位小数。',
  weight_kg: '体重请填 20–350 kg，最多两位小数。',
  age_years: '年龄请填 1–130 之间的整数。',
  formula_variant: '请选择估算参数。',
  activity_level: '请选择日常活动水平。',
  goal: '请选择目标。',
  goal_speed: '请选择目标速度。',
}

type FormProps = {
  fieldErrors: Record<string, string>
  initialValues: Partial<PlanningProfileWrite>
  isSaving: boolean
  onCancel: () => void
  onSave: (values: PlanningProfileWrite) => void
}

function ProfileEditForm({ fieldErrors, initialValues, isSaving, onCancel, onSave }: FormProps) {
  const { register, handleSubmit, setValue, setError, formState: { errors } } = useForm<PlanningProfileWrite>({
    defaultValues: initialValues, resolver: zodResolver(editSchema),
  })
  useEffect(() => {
    Object.entries(fieldErrors).forEach(([name, message], index) => {
      if (Object.hasOwn(messages, name)) setError(name as keyof PlanningProfileWrite, { type: 'server', message }, { shouldFocus: index === 0 })
    })
  }, [fieldErrors, setError])

  function error(name: keyof PlanningProfileWrite) {
    const current = errors[name]
    if (current?.type === 'server' && current.message && /[\u4e00-\u9fff]/.test(current.message)) return current.message
    return current ? messages[name] : undefined
  }

  return (
    <form className="space-y-4" noValidate onSubmit={handleSubmit(onSave)}>
      <fieldset disabled={isSaving} className="min-w-0 space-y-4 rounded-2xl border border-border/70 bg-card p-4">
        <div className="grid grid-cols-3 gap-2">
          {measurements.map(([name, label, unit, min, max]) => (
            <div key={name} className="min-w-0 space-y-2">
              <div className="flex flex-wrap items-center gap-x-1">
                <Label htmlFor={name}>{label}</Label><span className="text-xs text-muted-foreground">{unit}</span>
              </div>
              <Input id={name} type="number" min={min} max={max} step={name === 'age_years' ? 1 : 0.01}
                inputMode={name === 'age_years' ? 'numeric' : 'decimal'} aria-invalid={!!errors[name]}
                aria-describedby={errors[name] ? name + '-error' : undefined}
                className="px-1 text-center tabular-nums [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none"
                {...register(name, { valueAsNumber: name === 'age_years' })} />
            </div>
          ))}
        </div>
        {measurements.map(([name]) => <FieldError key={name} name={name} message={error(name)} />)}
        <fieldset className="min-w-0 space-y-2" aria-describedby={errors.formula_variant ? 'formula_variant-error' : undefined}>
          <legend className="mb-2 text-sm font-medium">用于目标估算的身体参数</legend>
          <div className="grid grid-cols-2 gap-1 rounded-xl bg-muted p-1">
            {(['male', 'female'] as const).map(variant => (
              <label key={variant} className="relative flex min-h-11 cursor-pointer items-center justify-center rounded-lg text-sm font-medium has-checked:bg-card has-checked:text-primary has-checked:shadow-sm has-focus-visible:ring-2 has-focus-visible:ring-ring">
                <input className="absolute inset-0 size-full cursor-pointer opacity-0" type="radio" value={`mifflin_st_jeor_${variant}`} {...register('formula_variant')} />
                使用{variant === 'male' ? '男性' : '女性'}参数
              </label>
            ))}
          </div>
          <FieldError name="formula_variant" message={error('formula_variant')} />
        </fieldset>
        <SelectField label="日常活动水平" options={activityLabels} registration={register('activity_level')} error={error('activity_level')} />
      </fieldset>
      <fieldset disabled={isSaving} className="min-w-0 space-y-4 rounded-2xl border border-border/70 bg-card p-4">
        <SelectField label="目标" options={goalLabels} registration={register('goal', {
          onChange: event => {
            const goal = event.target.value as PlanningProfile['goal']
            if (goal) setValue('goal_speed', speedByGoal[goal], { shouldDirty: true, shouldValidate: true })
          },
        })} error={error('goal')} />
        <SelectField label="目标速度" options={speedLabels} registration={register('goal_speed')} error={error('goal_speed')} />
      </fieldset>
      <div className="flex gap-3">
        <Button className="flex-1" disabled={isSaving} onClick={onCancel} type="button" variant="outline">取消</Button>
        <Button className="flex-[2]" disabled={isSaving} type="submit">{isSaving ? '正在保存…' : '保存个人资料'}</Button>
      </div>
    </form>
  )
}

function FieldError({ name, message }: { name: string; message?: string }) {
  return message ? <p className="text-sm text-destructive" id={name + '-error'} role="alert">{message}</p> : null
}

function SelectField({ error, label, options, registration }: {
  error?: string
  label: string
  options: Record<string, string>
  registration: UseFormRegisterReturn
}) {
  const { name } = registration
  return (
    <div className="space-y-2">
      <Label htmlFor={name}>{label}</Label>
      <select defaultValue="" aria-invalid={!!error} aria-describedby={error ? name + '-error' : undefined}
        className="h-11 w-full rounded-lg border border-input bg-card px-3 text-base outline-none focus-visible:ring-2 focus-visible:ring-ring aria-invalid:border-destructive"
        id={name} {...registration}>
        <option value="" disabled>请选择</option>
        {Object.entries(options).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </select>
      <FieldError name={name} message={error} />
    </div>
  )
}
