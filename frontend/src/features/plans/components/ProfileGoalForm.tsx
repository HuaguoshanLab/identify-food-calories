import { useEffect, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useQuery } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'

import { useAuth } from '@/auth/useAuth'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { ChevronRight, Pencil, RefreshCw, Sparkles, Utensils } from 'lucide-react'
import harvest from './plan-harvest.svg'

import { getMemoryPreferenceSummary } from '@/features/memory/api/client'
import { getPlanningProfile, PlanningApiError, startDietPlanning } from '../api/client'
import { profileGoalFormSchema, type DietPlanningStartResponse, type PlanningProfile, type ProfileGoalFormValues } from '../api/schemas'

const activityLabels: Record<string, string> = { sedentary: '久坐', light: '轻度', moderate: '中度', high: '高度', very_high: '非常高' }
const goalLabels: Record<string, string> = { maintain: '维持体重', loss: '减重', gain: '增重' }
const speedLabels: Record<string, string> = { maintain: '维持', gradual_loss: '循序渐进减重', gradual_gain: '循序渐进增重' }

const emptyValues: ProfileGoalFormValues = {
  height_cm: '', weight_kg: '', age_years: undefined as unknown as number, formula_variant: undefined as unknown as ProfileGoalFormValues['formula_variant'],
  activity_level: undefined as unknown as ProfileGoalFormValues['activity_level'], goal: undefined as unknown as ProfileGoalFormValues['goal'], goal_speed: undefined as unknown as ProfileGoalFormValues['goal_speed'], preference_reviewed: false, save_profile: false,
}

export type PreferenceSummaries = { exclusions: string[]; tastePreferences: string[] }

type ProfileGoalFormProps = {
  submitLabel?: string
  retryMessage?: string
  generating?: boolean
  initialValues?: PlanningProfile | null
  preferenceSummaries?: PreferenceSummaries
  isLoading?: boolean
  preferenceLoadError?: boolean
  profileLoadError?: boolean
  onStarted?: (snapshot: DietPlanningStartResponse) => void
}

export function ProfileGoalForm({ generating = false, submitLabel = '生成今日餐单', retryMessage, initialValues, preferenceSummaries, isLoading = false, preferenceLoadError = false, profileLoadError = false, onStarted }: ProfileGoalFormProps) {
  const { request } = useAuth()
  const [pageError, setPageError] = useState('')
  const profileQuery = useQuery({ queryKey: ['planning-profile'], queryFn: () => getPlanningProfile(request), enabled: initialValues === undefined })
  const memoriesQuery = useQuery({ queryKey: ['planning-preference-summary'], queryFn: () => getMemoryPreferenceSummary(request), enabled: preferenceSummaries === undefined })
  const form = useForm<ProfileGoalFormValues>({ defaultValues: emptyValues, resolver: zodResolver(profileGoalFormSchema) })
  const profile = initialValues === undefined ? profileQuery.data : initialValues
  const preferences = preferenceSummaries ?? memoriesQuery.data ?? { exclusions: [], tastePreferences: [] }
  const preferenceKey = JSON.stringify(preferences)

  useEffect(() => {
    // Background refetches can change what is being confirmed; never reuse stale consent.
    form.setValue('preference_reviewed', false)
  }, [form, preferenceKey])

  useEffect(() => {
    if (!profile) return
    form.reset({
      height_cm: String(Number(profile.height_cm)), weight_kg: String(Number(profile.weight_kg)), age_years: profile.age_years,
      formula_variant: profile.formula_variant, activity_level: profile.activity_level, goal: profile.goal, goal_speed: profile.goal_speed,
      preference_reviewed: false, save_profile: false,
    })
  }, [form, profile])

  const submit = form.handleSubmit(async (values) => {
    if (generating || !profile || profileLoadError || profileQuery.isError || preferenceLoadError || memoriesQuery.isError) return
    setPageError('')
    try {
      const snapshot = await startDietPlanning(request, {
        profile: {
          height_cm: values.height_cm, weight_kg: values.weight_kg, age_years: values.age_years,
          formula_variant: values.formula_variant, activity_level: values.activity_level, goal: values.goal, goal_speed: values.goal_speed,
          is_pregnant_or_breastfeeding: false, has_disease_or_treatment: false, uses_medication: false,
          has_eating_disorder_or_self_harm_risk: false, has_extreme_weight_control_goal: false,
        },
        preferences: { confirmed: values.preference_reviewed, exclusions: preferences.exclusions, taste_preferences: preferences.tastePreferences },
        save_profile: values.save_profile,
      })
      onStarted?.(snapshot)
    } catch (error) {
      if (error instanceof PlanningApiError) {
        const fieldMap: Record<string, keyof ProfileGoalFormValues> = {
          'profile.height_cm': 'height_cm', 'profile.weight_kg': 'weight_kg', 'profile.age_years': 'age_years',
          'profile.formula_variant': 'formula_variant', 'profile.activity_level': 'activity_level', 'profile.goal': 'goal', 'profile.goal_speed': 'goal_speed',
        }
        for (const [field, message] of Object.entries(error.fieldErrors)) {
          const target = fieldMap[field]
          if (target) form.setError(target, { type: 'server', message })
        }
        setPageError(error.message)
        return
      }
      setPageError('暂时无法生成计划。请检查资料和网络后重试；若问题持续，请稍后再试。')
    }
  })

  const loading = isLoading || profileQuery.isLoading || memoriesQuery.isLoading
  const showPreferenceLoadError = preferenceLoadError || memoriesQuery.isError

  const profileReady = Boolean(profile && !loading && !profileLoadError && !profileQuery.isError)

  const busy = generating || form.formState.isSubmitting
  const errorMessage = pageError || (!busy && retryMessage)
  const actionLabel = retryMessage ? '重新尝试' : submitLabel
  const ActionIcon = retryMessage && !busy ? RefreshCw : Sparkles
  return (
    <form className="space-y-4" noValidate onSubmit={event => { if (busy) event.preventDefault(); else void submit(event) }}>
      {loading ? <p role="status" className="py-4 text-sm text-muted-foreground">正在读取身体资料…</p>
        : profileLoadError || profileQuery.isError ? (
          <Alert variant="destructive"><AlertDescription>无法读取身体资料，请返回“我的”检查后重试。
            <a className="flex min-h-11 items-center text-primary underline" href="/app/me/profile">查看个人资料</a>
          </AlertDescription></Alert>
        ) : profile ? (
          <section aria-labelledby="body-data-title" className="rounded-2xl bg-accent px-5 pt-2 pb-4">
            <div className="flex items-center justify-between gap-2">
              <h2 id="body-data-title" className="text-sm font-medium text-primary">身体资料与目标</h2>
              <a className="inline-flex min-h-11 items-center gap-1 text-sm font-medium text-primary" href="/app/me/profile">
                <Pencil aria-hidden="true" className="size-3.5" />修改
              </a>
            </div>
            <p className="text-2xl font-bold tracking-tight text-primary">{goalLabels[profile.goal]}</p>
            <p className="mt-1 text-sm text-accent-foreground">
              {profile.goal_speed !== 'maintain' && `${speedLabels[profile.goal_speed]} · `}
              {activityLabels[profile.activity_level]}活动 · {profile.formula_variant === 'mifflin_st_jeor_male' ? '男性参数' : '女性参数'}
            </p>
            <dl className="mt-4 grid grid-cols-3 divide-x divide-primary/15 text-center">
              {[
                ['身高', `${Number(profile.height_cm)} cm`],
                ['体重', `${Number(profile.weight_kg)} kg`],
                ['年龄', `${profile.age_years} 岁`],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt className="text-xs text-accent-foreground">{label}</dt>
                  <dd className="mt-1 text-[15px] font-semibold tabular-nums">{value}</dd>
                </div>
              ))}
            </dl>
          </section>
        ) : (
          <section className="rounded-2xl bg-accent/70 px-5 pt-3 pb-5 text-center">
            <img alt="" className="mx-auto w-40" width="200" height="140" src={harvest} />
            <h2 className="mt-2 text-xl font-semibold">尚未设置身体资料</h2>
            <p className="mt-2 text-sm leading-6 text-accent-foreground">填写身高、体重和目标，生成适合你的每日餐单。</p>
            <a className="mt-4 inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 font-semibold text-primary-foreground hover:bg-primary/90" href="/app/me/profile">
              去填写<ChevronRight aria-hidden="true" className="size-4" />
            </a>
          </section>
        )}
      {!loading && (
        <section aria-labelledby="preference-title" className="rounded-2xl border border-border/60 bg-card px-4 pt-2 pb-3 text-sm">
          <div className="flex items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-base font-semibold" id="preference-title">
              <Utensils aria-hidden="true" className="size-4 text-primary" />本次饮食偏好
            </h2>
            <a className="inline-flex min-h-11 shrink-0 items-center text-primary" aria-label="管理饮食偏好" href="/app/me/memories">
              管理<ChevronRight aria-hidden="true" className="size-4" />
            </a>
          </div>
          {showPreferenceLoadError ? <Alert variant="destructive"><AlertDescription>暂时无法读取饮食偏好，请稍后重试。</AlertDescription></Alert> : (
            <div className="space-y-2 py-2 leading-6 text-muted-foreground [overflow-wrap:anywhere]">
              <p>忌口：{preferences.exclusions.length ? `已确认 ${preferences.exclusions.join('、')}` : '无'}</p>
              <p>口味：{preferences.tastePreferences.length ? `已确认 ${preferences.tastePreferences.join('、')}` : '不限'}</p>
            </div>
          )}
          {profileReady && !showPreferenceLoadError && (
            <label className="mt-2 flex min-h-12 cursor-pointer items-center gap-2.5 border-t pt-2 font-medium has-checked:text-primary">
              <input className="size-5 shrink-0" type="checkbox" disabled={busy} {...form.register('preference_reviewed')} />我已复核以上饮食偏好
            </label>
          )}
          {form.formState.errors.preference_reviewed?.message && <p className="text-sm text-destructive" role="alert">{form.formState.errors.preference_reviewed.message}</p>}
        </section>
      )}
      {errorMessage && <Alert variant="destructive"><AlertDescription>{errorMessage}</AlertDescription></Alert>}
      {profileReady && <Button className="h-12 w-full text-base font-semibold" aria-disabled={busy} disabled={showPreferenceLoadError} aria-label={actionLabel} type="submit">
        <ActionIcon aria-hidden="true" className="size-5" />{busy ? '正在生成餐单…' : actionLabel}
      </Button>}
    </form>
  )
}
