import { ScanLine, TextSearch, Settings2 } from 'lucide-react'
import { ConsolePage, LoadError, Refresh } from '@/components/ConsolePage'
import { zodResolver } from '@hookform/resolvers/zod'
import { useEffect, useRef, useState } from 'react'
import { useForm, type UseFormRegisterReturn } from 'react-hook-form'

import { AlertDialog, AlertDialogContent } from '@/components/ui/AlertDialog'
import { useAdminAuth } from '@/auth/AdminAuthProvider'

import {
  RuntimeConfigApiError,
  type ModelService,
  type RuntimeConfig,
  type RuntimeConfigFormValues,
  readRuntimeConfig,
  readModelServices,
  runtimeConfigFormSchema,
  saveRuntimeConfig,
} from './api'

type RuntimeConfigSummaryPageProps = Readonly<{
  accessToken: string | undefined
  onSessionExpired: () => void
}>

const emptyValues: RuntimeConfigFormValues = {
  provider: 'deepseek', model_alias: 'deepseek-flash', enabled: true,
  single_call_cap_usd: '0', period_cap_usd: '0', input_usd_per_m: '0.30', output_usd_per_m: '1.20', reason: '',
}

function toFormValues(config: RuntimeConfig): RuntimeConfigFormValues {
  return {
    provider: config.provider, model_alias: 'deepseek-flash', enabled: config.enabled,
    single_call_cap_usd: config.single_call_cap_usd, period_cap_usd: config.period_cap_usd,
    input_usd_per_m: config.model_alias === 'deepseek-v4-flash' ? '0.30' : config.input_usd_per_m,
    output_usd_per_m: config.model_alias === 'deepseek-v4-flash' ? '1.20' : config.output_usd_per_m, reason: '',
  }
}

function ForbiddenPage() {
  return <main className="mx-auto max-w-2xl p-8"><h1 className="text-[28px] font-semibold leading-9">无后台访问权限</h1><p className="mt-4">你的当前账号没有管理权限。请使用管理员账号登录。</p></main>
}

function Field({ label, value }: Readonly<{ label: string, value: string | number }>) {
  return <div className="flex justify-between gap-4 border-b py-3 text-sm"><dt className="text-muted-foreground">{label}</dt><dd className="admin-numeric text-right font-medium break-all">{value}</dd></div>
}

const capabilityCopy = {
  text_reasoning: { title: '文字饮食理解', description: '理解餐食描述和修正要求，估算营养，生成餐单与周复盘。' },
  image_understanding: { title: '食物图片识别', description: '识别图片中的菜品、可见份量和置信度。由文字模型提供营养估算。' },
} as const

function ServiceCard({ service, config }: Readonly<{ service: ModelService, config?: RuntimeConfig }>) {
  const copy = capabilityCopy[service.capability]
  const text = service.capability === 'text_reasoning'
  const enabled = service.enabled && (!text || config?.enabled)
  const Icon = text ? TextSearch : ScanLine
  return <article className="panel p-5 sm:p-6" aria-label={copy.title}>
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="flex items-center gap-3 text-lg font-semibold"><span className="icon-box"><Icon /></span>{copy.title}</h2>
      <span className="status-tag" data-tone={enabled ? 'success' : 'warning'}>{enabled ? '已启用' : !service.enabled ? '服务端未启用' : config ? '策略已停用' : '尚无策略'}</span>
    </div>
    <p className="mt-4 text-sm leading-6 text-muted-foreground">{copy.description}</p>
    <dl className="mt-3">
      <Field label="模型服务商" value={service.provider_label} />
      <Field label="使用模型" value={service.model_label} />
      <Field label="单次最长等待" value={`${service.timeout_seconds} 秒`} />
      {service.output_token_cap ? <Field label="单次最大输出" value={`${service.output_token_cap} token`} /> : null}
      {service.pixel_cap ? <Field label="最大图片像素" value={service.pixel_cap.toLocaleString('zh-CN')} /> : null}
    </dl>
    <p className="mt-4 text-sm text-muted-foreground">{service.configuration_source === 'admin_policy' ? '可调整文字模型的启用状态、预算与估算单价。' : '由服务端配置，可在此查看当前参数。'}</p>
    {text && config && <div className="mt-3 flex flex-wrap items-center gap-2 text-sm font-medium text-primary">
      <p>当前运行策略：第 {config.version} 版</p>
      <span className="text-muted-foreground">{config.enabled ? '策略已启用' : '策略已停用'}</span>
    </div>}
  </article>
}

export function RuntimeConfigSummaryPage({ accessToken, onSessionExpired }: RuntimeConfigSummaryPageProps) {
  const [config, setConfig] = useState<RuntimeConfig>()
  const [services, setServices] = useState<ModelService[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'forbidden' | 'expired' | 'empty'>('loading')
  const [error, setError] = useState('')
  const [dialogOpen, setDialogOpen] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const [revision, reload] = useState(0)
  const [saved, setSaved] = useState(false)
  const [conflict, setConflict] = useState(false)
  const form = useForm<RuntimeConfigFormValues>({ defaultValues: emptyValues, resolver: zodResolver(runtimeConfigFormSchema) })

  function secureFailure(requestError: unknown) {
    if (!(requestError instanceof RuntimeConfigApiError)) return false
    if (requestError.status === 401) {
      onSessionExpired()
      setConfig(undefined)
      setState('expired')
      return true
    }
    if (requestError.status === 403) {
      onSessionExpired()
      setConfig(undefined)
      setState('forbidden')
      return true
    }
    return false
  }

  useEffect(() => {
    let active = true
    if (!accessToken) {
      setState('expired')
      return () => { active = false }
    }
    setState('loading')
    setSaved(false)
    void Promise.all([readModelServices(accessToken), readRuntimeConfig(accessToken).catch((requestError: unknown) => {
      if (requestError instanceof RuntimeConfigApiError && requestError.status === 404) return undefined
      throw requestError
    })]).then(([inventory, next]) => {
      if (!active) return
      setServices(inventory.services)
      setConfig(next)
      if (next) form.reset(toFormValues(next))
      setState('ready')
    }).catch((requestError: unknown) => {
      if (!active) return
      if (secureFailure(requestError)) return
      setError('暂时无法读取模型服务配置，请稍后重试。')
      setState('empty')
    })
    return () => { active = false }
  // The token is runtime-only; changing it requires a fresh RBAC-backed read.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken, revision])

  if (state === 'forbidden') return <ForbiddenPage />
  if (state === 'expired') return <main className="mx-auto max-w-2xl p-8"><h1 className="text-[28px] font-semibold leading-9">登录已失效，请重新登录。</h1></main>
  if (state === 'loading') return <main aria-busy="true" className="admin-runtime-root">正在读取当前运行配置…</main>
  const token = accessToken

  function openDialog() {
    setError('')
    setConflict(false)
    form.reset(config ? toFormValues(config) : emptyValues)
    setDialogOpen(true)
  }

  async function submit(values: RuntimeConfigFormValues) {
    if (!token || submitting || conflict) return
    const budgetFields = [
      values.single_call_cap_usd,
      values.period_cap_usd,
      values.input_usd_per_m,
      values.output_usd_per_m,
    ]
    if (budgetFields.some((value) => !Number.isFinite(Number(value)) || Number(value) <= 0)) {
      setError('所有预算与价格必须为正数，配置未保存。')
      return
    }
    if (!config && !values.enabled) {
      setError('创建首个运行配置时必须启用未来调用策略。')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      const next = await saveRuntimeConfig(token, values, crypto.randomUUID(), config?.version ?? 0)
      setConfig(next)
      setSaved(true)
      form.reset(toFormValues(next))
      setDialogOpen(false)
    } catch (requestError) {
      if (secureFailure(requestError)) setDialogOpen(false)
      else if (requestError instanceof RuntimeConfigApiError && requestError.status === 409) {
        setConflict(true)
        setError('配置已被其他管理员更新；你的编辑仍保留，请重新核对后再确认。')
      } else setError('暂时无法保存未来运行配置，请稍后重试。')
    } finally {
      setSubmitting(false)
    }
  }

  const refresh = () => reload(v => v + 1)
  return <ConsolePage id="runtime-config-main" title="模型服务配置" description="查看文字与图片服务的运行参数。密钥和接口地址由服务端管理。"
    actions={<Refresh busy={submitting} onClick={refresh} />}>
    {state === 'empty' ? <LoadError retry={refresh}>{error}</LoadError> : <>
      {saved && <p className="admin-notice" role="status">已保存第 {config?.version} 版策略，仅对后续调用生效。</p>}
      <section className="grid gap-4 lg:grid-cols-2" aria-label="模型服务列表">{services.map(service =>
        <ServiceCard config={service.capability === 'text_reasoning' ? config : undefined} key={service.capability} service={service} />
      )}</section>
      <section className="panel">
        <div className="panel-title flex-wrap">
          <h2>{config ? '文字模型预算与单价' : '文字模型尚无运行策略'}</h2>
          <button className="btn btn-primary" onClick={openDialog}><Settings2 />修改文字模型设置</button>
        </div>
        {config ? <div className="px-5 pb-5">
          <dl className="grid gap-4 rounded-xl bg-muted p-4 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ['单次调用上限', config.single_call_cap_usd], ['周期上限', config.period_cap_usd],
              ['输入 / 百万 token', config.input_usd_per_m], ['输出 / 百万 token', config.output_usd_per_m],
            ].map(([name, value]) => <div key={name}><dt className="text-sm text-muted-foreground">{name}</dt>
              <dd className="mt-1 text-xl font-semibold tabular-nums">${value.replace(/(\.\d{2,}?)0+$/, '$1')}</dd></div>)}
          </dl>
          <p className="mt-4 text-sm text-muted-foreground">金额单位为美元。周期扣费账本尚未完整实现，周期上限仅为配置值，不能保证实际费用不超限。</p>
        </div> : <p className="px-5 pb-5 text-sm text-muted-foreground">创建并启用首个策略后，新的文字分析任务才能调用模型。</p>}
      </section>
    </>}
    <AlertDialog.Root onOpenChange={open => { if (!submitting) setDialogOpen(open) }} open={dialogOpen}><AlertDialogContent aria-labelledby="runtime-config-dialog-title" initialFocus={cancelRef}>
      <AlertDialog.Title className="text-xl font-semibold" id="runtime-config-dialog-title">确认变更未来运行配置？</AlertDialog.Title>
      <AlertDialog.Description className="mt-2 text-sm text-muted-foreground">将创建第 {(config?.version ?? 0) + 1} 版策略。已开始的任务不受影响，变更原因会写入审计。</AlertDialog.Description>
      <fieldset disabled={submitting} className="mt-4 grid min-w-0 gap-3 rounded-xl border p-3 sm:grid-cols-2 sm:p-4"><legend className="px-1 text-sm font-medium">未来调用策略</legend>
        <label className="col-span-full flex items-center gap-2 text-sm"><input className="size-4 accent-primary" type="checkbox" {...form.register('enabled')} />启用新的运行配置</label>
        <ConfigNumberField label="单次调用上限（USD）" registration={form.register('single_call_cap_usd')} />
        <ConfigNumberField label="周期上限（USD）" registration={form.register('period_cap_usd')} />
        <ConfigNumberField label="输入价格（USD / 百万 token）" registration={form.register('input_usd_per_m')} />
        <ConfigNumberField label="输出价格（USD / 百万 token）" registration={form.register('output_usd_per_m')} />
      </fieldset>
      <label className="mt-4 grid gap-2 text-sm" htmlFor="runtime-config-reason">变更原因<textarea className="min-h-24 rounded-md border bg-background p-3" maxLength={500} disabled={submitting} id="runtime-config-reason" {...form.register('reason')} /></label>
      {form.formState.errors.reason?.message ? <p className="mt-1 text-sm" role="alert">{form.formState.errors.reason.message}</p> : null}
      {error && <p className="admin-error mt-3" role="alert">{error}</p>}
      <div className="mt-5 flex flex-wrap justify-end gap-3">
        <AlertDialog.Close className="btn" disabled={submitting} ref={cancelRef} type="button">取消</AlertDialog.Close>
        {conflict ? <button className="btn" onClick={() => { setDialogOpen(false); refresh() }}>放弃编辑并刷新</button> :
          <button className="btn btn-primary" disabled={submitting}
            onClick={form.handleSubmit(submit, errors => setError(Object.keys(errors).some(k => k !== 'reason') ? '预算与价格请填写正数，可使用小数。' : ''))}
            type="button">{submitting ? '正在保存…' : '确认保存未来配置'}</button>}
      </div>
    </AlertDialogContent></AlertDialog.Root>
  </ConsolePage>
}

export function AdminRuntimeConfigSummaryPage() {
  const { accessToken, clearSession } = useAdminAuth()
  return <RuntimeConfigSummaryPage accessToken={accessToken} onSessionExpired={clearSession} />
}

function ConfigNumberField({ label, registration }: Readonly<{ label: string, registration: UseFormRegisterReturn }>) {
  const id = `runtime-config-${registration.name.replaceAll('_', '-')}`
  return <label className="admin-field" htmlFor={id}>{label}<input className="min-w-0" id={id} inputMode="decimal" type="text" {...registration} /></label>
}
