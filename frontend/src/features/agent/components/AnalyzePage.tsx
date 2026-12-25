import { useCallback, useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { Camera, ChevronDown, ChevronUp, CircleAlert, Pencil, ImagePlus, MessageSquareText, Sparkles, RefreshCw, ShieldCheck, Trash2, X } from 'lucide-react'
import { MealSaveCard } from './MealSaveCard'
import { FoodCorrectionForm } from './FoodCorrectionForm'

import { scrollToPageContent } from '@/layouts/scrollToPageContent'
import { useAuth } from '@/auth/useAuth'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { MealIllustration } from '@/components/MealIllustration'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { createAgentImageThread, createAgentThread, deleteAgentThread, getAgentThread, submitAgentInput, uploadAgentMealImage } from '../api/client.generated'
import { agentErrorResponseSchema, agentImageAcceptedResponseSchema, agentThreadSnapshotSchema, type AgentThreadSnapshot } from '../api/schemas.generated'
import type { SafeStreamStage } from '../api/stream'
import { useAgentEventStream } from '../stream/useAgentEventStream'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { confirmMealRecord, localMealTime, suggestedMealSlot, mealMetadataFormSchema, type MealMetadataForm } from '@/features/records/api/client'
import { SafeProgressStages } from './SafeProgressStages'

const MAX_DESCRIPTION_LENGTH = 1000
const MAX_IMAGE_BYTES = 10 * 1024 * 1024
const ACCEPTED_IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp'])

// Display known English names in Chinese, including names from earlier saved reports.
const FOOD_DISPLAY_NAMES: Readonly<Record<string, string>> = {
  rice: '米饭', 'cooked rice': '米饭', 'rice, white, long-grain, regular, cooked, enriched': '米饭',
  'chicken breast': '鸡胸肉', 'cooked chicken breast': '鸡胸肉', 'chicken breast, cooked, skinless': '鸡胸肉',
  'boiled egg': '水煮蛋', 'hard boiled egg': '水煮蛋', 'egg, whole, cooked, hard-boiled': '水煮蛋',
  broccoli: '西兰花', 'cooked broccoli': '西兰花', 'broccoli, cooked': '西兰花',
  potato: '土豆', 'boiled potato': '土豆', 'potatoes, boiled': '土豆',
  salmon: '三文鱼', 'cooked salmon': '三文鱼', 'salmon, atlantic, cooked': '三文鱼',
  'ground beef': '牛肉末', 'lean ground beef': '牛肉末', 'beef, ground, lean, cooked': '牛肉末',
}

type AnalysisStatus = 'idle' | 'validating-image' | 'uploading-image' | 'submitting' | 'deleting' | 'error' | 'completed'
type ReportItem = { item_id?: string; name: string; grams: string; energy_kcal?: string; protein_g?: string; fat_g?: string; carbohydrate_g?: string; is_estimated?: boolean }
type Candidate = { item_id: string; food_id: string; catalog_version: string; label: string }
type ClarificationQuestion = { item_id: string; field: 'grams' | 'food' | 'preparation' | 'edible_portion'; message: string; candidates: Candidate[] }
type AnalysisReport = {
  items?: ReportItem[]
  understood_items?: Array<{ item_id: string; name: string; grams: string | null }>
  questions?: ClarificationQuestion[]
  unaccounted_items?: string[]
  is_partial?: boolean
  totals?: Record<string, string>
  disclaimer?: string
  context_references?: string[]
}

const SAFE_UNACCOUNTED_ITEM_LABEL = '未能匹配的餐品'
const INTERNAL_ITEM_IDENTIFIER = /^(?:item|food)[_-]?\d+$/i

function displayFoodName(name: string): string {
  return FOOD_DISPLAY_NAMES[name.trim().toLocaleLowerCase()] ?? name
}

function displayFoodCandidate(label: string): string {
  const name = label.replace(/(?:（[^）]+）|\([^)]+\))$/, '').trim()
  const localizedName = displayFoodName(name)
  return localizedName === name ? label : localizedName
}

function displayUnaccountedItems(
  itemIds: readonly string[] | undefined,
  understoodItems: AnalysisReport['understood_items'],
): string {
  if (!itemIds?.length) return '请补充菜品和份量'
  const namesById = new Map(understoodItems?.map((item) => [item.item_id, item.name]))
  return itemIds.map((itemId) => {
    const name = namesById.get(itemId)?.trim()
    if (!name || name === itemId || INTERNAL_ITEM_IDENTIFIER.test(name)) {
      return SAFE_UNACCOUNTED_ITEM_LABEL
    }
    return displayFoodName(name)
  }).join('、')
}

async function safeErrorMessage(response: Response, fallback: string): Promise<string> {
  const body = await response.json().catch(() => undefined)
  const parsed = agentErrorResponseSchema.safeParse(body)
  return parsed.success ? parsed.data.error.message : fallback
}

function recoveryContent(code: string | null | undefined) {
  if (code === 'OUTCOME_UNKNOWN') return { title: '正在确认本次请求状态', body: '为避免重复收费，系统不会自动再次提交。', action: '发起新的分析' }
  if (code === 'LIMIT_REACHED') return { title: '本次分析达到运行上限', body: '请开始新的分析，或改为文字描述。', action: '开始新的分析' }
  if (code === 'VISION_ANALYSIS_FAILED') return { title: '图片未能识别', body: '你可以改用文字描述这餐。', action: '改为文字描述这餐' }
  if (code === 'RUNTIME_FAILURE' || code === 'CHECKPOINT_PERSIST_FAILED') return { title: '分析服务暂时不可用', body: '这不是餐食描述错误，请稍后重新尝试。', action: '重新尝试' }
  return { title: '本次餐食分析未完成', body: '请检查餐食描述后重新尝试。', action: '检查餐食描述' }
}

const macroSegments = [
  { key: 'protein_g', label: '蛋白质', factor: 4, color: 'var(--macro-protein)' },
  { key: 'fat_g', label: '脂肪', factor: 9, color: 'var(--macro-fat)' },
  { key: 'carbohydrate_g', label: '碳水', factor: 4, color: 'var(--macro-carbs)' },
] as const

function MacroComposition({ totals }: { totals: Record<string, string> }) {
  const energy = Number(totals.energy_kcal) || 0
  const values = macroSegments.map((macro) => ({ ...macro, value: Number(totals[macro.key]) || 0 }))
  const macroEnergy = values.reduce((sum, macro) => sum + macro.value * macro.factor, 0)
  const shares = values.map((macro) => ({ ...macro, share: macroEnergy > 0 ? macro.value * macro.factor / macroEnergy * 100 : 0 }))
  const segments = shares.map((macro, index) => ({
    ...macro,
    offset: shares.slice(0, index).reduce((sum, previous) => sum + previous.share, 0),
  }))

  return <Card aria-label="营养素构成" className="gap-3 py-3 [--card-spacing:--spacing(3)]"><CardHeader className="pb-1"><h2 className="text-base font-semibold leading-6">营养素构成</h2></CardHeader><CardContent className="space-y-3"><div className="relative mx-auto size-40" role="img" aria-label={`总热量 ${energy} kcal；营养素估算供能占比：${segments.map((segment) => `${segment.label} ${segment.share.toFixed(1)}%`).join('，')}`}><svg aria-hidden="true" className="size-full -rotate-90" viewBox="0 0 200 200"><circle cx="100" cy="100" fill="none" r="72" stroke="var(--muted)" strokeWidth="26" />{segments.filter((segment) => segment.share > 0).map((segment) => <circle cx="100" cy="100" fill="none" key={segment.key} pathLength="100" r="72" stroke={segment.color} strokeDasharray={`${Math.max(0, segment.share - Math.min(1.2, segment.share / 2))} 100`} strokeDashoffset={-segment.offset} strokeWidth="26" />)}</svg><div aria-hidden="true" className="absolute inset-0 flex flex-col items-center justify-center gap-0.5"><span className="text-[13px] font-medium text-muted-foreground">总热量</span><span className="tabular-nums text-xl font-bold leading-6">{energy}</span><span className="text-[13px] text-muted-foreground">kcal</span></div></div><dl className="grid grid-cols-3 gap-2 text-center">{segments.map((segment) => <div key={segment.key}><dt className="flex items-center justify-center gap-1 text-[13px] font-semibold"><span aria-hidden="true" className="size-2 rounded-full" style={{ backgroundColor: segment.color }} />{segment.label}</dt><dd className="mt-0.5 tabular-nums text-[13px] font-semibold text-muted-foreground">{segment.value.toFixed(1)}g</dd></div>)}</dl></CardContent></Card>
}

export function AnalyzePage() {
  const textInputRef = useRef<HTMLTextAreaElement>(null)
  const cameraInputRef = useRef<HTMLInputElement>(null)
  const galleryInputRef = useRef<HTMLInputElement>(null)
  const { request, status: authenticationStatus } = useAuth()
  const [inputMode, setInputMode] = useState<'image' | 'text'>('image')
  const [description, setDescription] = useState('')
  const [fieldError, setFieldError] = useState<string>()
  const [imageError, setImageError] = useState<string>()
  const [status, setStatus] = useState<AnalysisStatus>('idle')
  const [snapshot, setSnapshot] = useState<AgentThreadSnapshot>()
  const [retainedReport, setRetainedReport] = useState<AnalysisReport>()
  const [correctionPending, setCorrectionPending] = useState(false)
  const [progress, setProgress] = useState('')
  const [progressStage, setProgressStage] = useState<SafeStreamStage>()
  const [selectedImage, setSelectedImage] = useState<File>()
  const [imagePreviewUrl, setImagePreviewUrl] = useState<string>()
  const [selectedCandidates, setSelectedCandidates] = useState<Record<string, string>>({})
  const [gramAnswers, setGramAnswers] = useState<Record<string, string>>({})
  const [preparationAnswers, setPreparationAnswers] = useState<Record<string, string>>({})
  const [expandedFoodItems, setExpandedFoodItems] = useState<Record<string, boolean>>({})
  const [editingFood, setEditingFood] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const [savedRecordId, setSavedRecordId] = useState<string>()
  const [savingRecord, setSavingRecord] = useState(false)
  const saveForm = useForm<MealMetadataForm>({ resolver: zodResolver(mealMetadataFormSchema), defaultValues: { mealSlot: suggestedMealSlot(), consumedAt: localMealTime() } })
  const resetSaveForm = saveForm.reset
  const saveLock = useRef(false)
  const [saveError, setSaveError] = useState('')
  const [followupError, setFollowupError] = useState('')
  const [streamGeneration, setStreamGeneration] = useState(0)
  const activeThreadRef = useRef<string | undefined>(undefined)

  const applySnapshot = useCallback(async (response: Response, waitForResume = false) => {
    if (!response.ok) throw new Error('agent snapshot request failed')
    let next = agentThreadSnapshotSchema.parse(await response.json())
    // A 202 can precede the worker leaving "waiting". Opening SSE then would
    // replay the previous question and close before the new result arrives.
    if (waitForResume) {
      for (const delay of [100, 200, 400, 800]) {
        if (next.status !== 'waiting') break
        await new Promise((resolve) => setTimeout(resolve, delay))
        if (activeThreadRef.current !== next.thread_id) return
        const refreshed = await getAgentThread(request, next.thread_id)
        if (!refreshed.ok) throw new Error('agent snapshot request failed')
        next = agentThreadSnapshotSchema.parse(await refreshed.json())
      }
    }
    if (activeThreadRef.current !== next.thread_id) {
      setSavedRecordId(undefined)
      setSaveError('')
      setEditingFood(false)
      setExpandedFoodItems({})
      setRetainedReport(undefined)
      setCorrectionPending(false)
      resetSaveForm({ mealSlot: suggestedMealSlot(), consumedAt: localMealTime() })
    }
    if (next.status === 'completed' && next.report) {
      setRetainedReport(next.report as AnalysisReport)
      setCorrectionPending(false)
    }
    if (next.status === 'waiting' || next.status === 'retryable' || next.status === 'terminal') setCorrectionPending(false)
    setSnapshot(next)
    setStatus(next.status === 'completed' ? 'completed' : next.status === 'retryable' || next.status === 'terminal' ? 'error' : 'idle')
    if (next.status === 'completed') { setProgress('分析报告已生成。'); setProgressStage('completed') }
    if (next.status === 'retryable' || next.status === 'terminal') { setProgress('分析未能完成。'); setProgressStage(next.status) }
    // A replayed waiting snapshot must not erase an answer the user is correcting.
    if (activeThreadRef.current !== next.thread_id || next.status !== 'waiting') {
      setSelectedCandidates({})
      setGramAnswers({})
      setPreparationAnswers({})
      setFollowupError('')
    }
    activeThreadRef.current = next.thread_id
    const url = new URL(window.location.href)
    url.searchParams.set('thread', next.thread_id)
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
  }, [request, resetSaveForm])

  const refreshSnapshot = useCallback(async (threadId: string) => {
    await applySnapshot(await getAgentThread(request, threadId))
  }, [applySnapshot, request])

  useEffect(() => {
    if (authenticationStatus !== 'authenticated') return
    const threadId = new URL(window.location.href).searchParams.get('thread')
    if (!threadId || snapshot?.thread_id === threadId) return
    void getAgentThread(request, threadId).then(applySnapshot).catch(() => {
      const url = new URL(window.location.href)
      url.searchParams.delete('thread')
      window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
    })
  }, [applySnapshot, authenticationStatus, request, snapshot?.thread_id])
  useEffect(() => {
    if (!imagePreviewUrl) return
    return () => URL.revokeObjectURL(imagePreviewUrl)
  }, [imagePreviewUrl])
  useAgentEventStream({ threadId: snapshot?.thread_id, streamGeneration, request, onEvent: (event) => {
    if (snapshot?.status === 'retryable' || snapshot?.status === 'terminal' || snapshot?.status === 'completed') return
    setProgressStage(event.stage)
  }, onInvalidEvent: () => { setStatus('error'); setProgressStage('retryable'); setProgress('分析进度暂时不可用，请重新尝试。') }, onSnapshot: applySnapshot })

  const isBusy = savingRecord || correctionPending || ['validating-image', 'uploading-image', 'submitting', 'deleting'].includes(status)
  const report = (snapshot?.report as AnalysisReport | undefined) ?? (correctionPending ? retainedReport : undefined)
  const editableFoods = report?.items?.flatMap((item) => item.item_id
    ? [{ id: item.item_id, name: item.name, label: displayFoodName(item.name), grams: item.grams }]
    : []) ?? []
  const hasCalculatedItems = Boolean(report?.items?.length)
  const canDisplayReport = !report?.is_partial || hasCalculatedItems
  const waiting = snapshot?.status === 'waiting' && report?.questions?.length
  const missingExpectedContent = Boolean(snapshot && (
    (snapshot.status === 'waiting' && !report?.questions?.length)
    || (snapshot.status === 'completed' && !report?.totals)
  ))
  const recoveryCode = typeof snapshot?.recovery_code === 'string' ? snapshot.recovery_code : undefined
  const recovery = !isBusy && (snapshot?.status === 'retryable' || snapshot?.status === 'terminal') ? recoveryContent(recoveryCode) : undefined

  const resultRef = useRef<HTMLDivElement>(null)
  const resultKey = snapshot && (waiting || (snapshot.status === 'completed' && report?.totals))
    ? `${snapshot.thread_id}:${snapshot.status}`
    : undefined

  // Keep repeated stream updates from interrupting reading or editing.
  useEffect(() => {
    if (resultKey) scrollToPageContent(resultRef.current)
  }, [resultKey])

  function focusTextFallback() {
    setInputMode('text')
    window.requestAnimationFrame(() => textInputRef.current?.focus())
  }

  async function submitImage(file: File, existingThreadId?: string) {
    setImageError(undefined)
    setStatus('validating-image')
    setProgressStage(undefined)
    setProgress('正在检查图片')
    if (!ACCEPTED_IMAGE_TYPES.has(file.type)) {
      setStatus('error')
      setImageError('这张图片无法安全分析。请选择 JPG、PNG 或 WebP 格式的餐食图片。')
      return
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setStatus('error')
      setImageError('图片超过 10 MB 限制，请选择更小的文件。')
      return
    }
    try {
      const threadId = existingThreadId ?? agentThreadSnapshotSchema.parse(await (await createAgentImageThread(request)).json()).thread_id
      if (!existingThreadId) await refreshSnapshot(threadId)
      setStatus('uploading-image')
      setProgress('正在识别菜品')
      setProgressStage('perception')
      const response = await uploadAgentMealImage(request, threadId, file, `image-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`)
      if (!response.ok) {
        setStatus('error')
        setProgressStage('retryable')
        setImageError(await safeErrorMessage(response, '图片上传未完成，请重新选择后重试。'))
        return
      }
      agentImageAcceptedResponseSchema.parse(await response.json())
      setStreamGeneration((generation) => generation + 1)
      await refreshSnapshot(threadId)
    } catch {
      setStatus('error')
      setProgressStage('retryable')
      setImageError('服务暂时不可用。系统未重复提交同一分析，请重新选择图片或改用文字描述。')
    }
  }

  function handleImageChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setSelectedImage(file)
    setImagePreviewUrl(ACCEPTED_IMAGE_TYPES.has(file.type) && typeof URL.createObjectURL === 'function'
      ? URL.createObjectURL(file)
      : undefined)
    void submitImage(file)
  }

  function clearSelectedImage() {
    setSelectedImage(undefined)
    setImagePreviewUrl(undefined)
    setImageError(undefined)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const inputText = description.trim()
    if (!inputText) { setFieldError('请先描述这餐吃了什么。'); return }
    if (description.length > MAX_DESCRIPTION_LENGTH) { setFieldError(`描述最多可输入 ${MAX_DESCRIPTION_LENGTH} 个字符。`); return }
    setFieldError(undefined)
    setProgress('正在提交描述')
    setProgressStage('perception')
    setStatus('submitting')
    try { await applySnapshot(await createAgentThread(request, { input_text: inputText })) } catch { setStatus('error'); setProgressStage('retryable'); setProgress('暂时无法完成分析，请检查描述后重试。') }
  }

  function retryAnalysis() {
    if (isBusy) return
    if (inputMode === 'image') {
      if (selectedImage) void submitImage(selectedImage)
      else {
        setImageError('请重新选择餐食图片后重试。')
        galleryInputRef.current?.click()
      }
      return
    }
    if (!description.trim()) { setProgress('请重新描述餐食后再试。'); focusTextFallback(); return }
    textInputRef.current?.form?.requestSubmit()
  }

  async function submitFollowup(payload: Record<string, unknown>) {
    if (!snapshot) return
    setFollowupError('')
    setProgress('正在应用补充信息')
    setProgressStage('perception')
    setStatus('submitting')
    try {
      const response = await submitAgentInput(request, snapshot.thread_id, { kind: 'description', text: JSON.stringify(payload) })
      if (!response.ok) {
        setFollowupError(await safeErrorMessage(response, '这次补充没有生效，请检查后重试。'))
        setStatus(snapshot.status === 'completed' ? 'completed' : 'idle')
        setProgressStage(snapshot.status === 'completed' ? 'completed' : undefined)
        return
      }
      setEditingFood(false)
      if ('corrections' in payload) setCorrectionPending(true)
      await applySnapshot(await getAgentThread(request, snapshot.thread_id), snapshot.status === 'waiting')
      setStreamGeneration((generation) => generation + 1)
    } catch { setCorrectionPending(false); setStatus(snapshot.status === 'completed' ? 'completed' : 'idle'); setProgressStage(snapshot.status === 'completed' ? 'completed' : undefined); setFollowupError('这次补充没有生效，请检查后重试。') }
  }

  function submitClarification() {
    const answers: Record<string, Record<string, string>> = {}
    for (const question of report?.questions ?? []) {
      if (question.field === 'food' && selectedCandidates[question.item_id]) {
        const candidate = question.candidates.find(({ food_id }) => food_id === selectedCandidates[question.item_id])
        // The backend validates this against the offered candidate.  Omitting the catalog
        // version makes a valid selection an intentional no-op, because an ID alone is not
        // stable across catalog publications.
        if (candidate) answers[question.item_id] = { candidate_id: candidate.food_id, catalog_version: candidate.catalog_version }
      }
      if ((question.field === 'grams' || question.field === 'edible_portion') && gramAnswers[question.item_id]?.trim()) answers[question.item_id] = { grams: gramAnswers[question.item_id].trim() }
    }
    for (const question of report?.questions ?? []) {
      if (question.field === 'preparation' && preparationAnswers[question.item_id]?.trim()) answers[question.item_id] = { name: preparationAnswers[question.item_id].trim() }
    }
    if (Object.keys(answers).length !== (report?.questions?.length ?? 0)) { setFollowupError('请完成所有补充项；系统不会替你自动选择候选。'); return }
    void submitFollowup({ answers })
  }

  async function confirmDeletion() {
    if (!snapshot) return
    setStatus('deleting')
    setDeleteError('')
    try {
      const response = await deleteAgentThread(request, snapshot.thread_id)
      if (!response.ok) throw new Error('agent deletion request failed')
      setSnapshot(undefined); setDescription(''); setEditingFood(false); setSelectedCandidates({}); setGramAnswers({})
      setPreparationAnswers({})
      setProgressStage(undefined)
      setProgress('删除请求已提交：分析、事件流和本地缓存已关闭，数据将在 24 小时内清理。')
      setStatus('idle'); setDeleteOpen(false)
      const url = new URL(window.location.href); url.searchParams.delete('thread')
      window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
    } catch { setStatus('completed'); setDeleteError('无法提交删除请求。请检查网络后重试；当前分析仍保留。') }
  }

  function startNewImageAnalysis() {
    setSnapshot(undefined); clearSelectedImage(); setProgress(''); setProgressStage(undefined); setStatus('idle')
    setEditingFood(false)
    setFollowupError('')
    if (inputMode === 'text') focusTextFallback()
    const url = new URL(window.location.href); url.searchParams.delete('thread')
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
  }

  async function confirmSave(values: MealMetadataForm) {
    if (!snapshot || snapshot.status !== 'completed' || savedRecordId || editingFood || correctionPending || saveLock.current) return
    saveLock.current = true
    setSavingRecord(true); setSaveError('')
    try {
      const record = await confirmMealRecord(request, snapshot.thread_id, `save-${crypto.randomUUID()}`, { mealSlot: values.mealSlot, consumedAt: new Date(values.consumedAt).toISOString() })
      setSavedRecordId(record.id)
    } catch { setSaveError('保存失败，请稍后重试。') } finally { saveLock.current = false; setSavingRecord(false) }
  }

  return (
    <section className="mx-auto w-full max-w-xl space-y-4 pb-4">
      <div role="group" aria-label="录入方式" className="grid grid-cols-2 gap-1 rounded-2xl bg-primary/[0.07] p-1">
        {(['image', 'text'] as const).map((mode) => {
          const active = mode === inputMode
          const photo = mode === 'image'
          const Icon = photo ? Camera : MessageSquareText
          const title = photo ? '餐食照片' : '文字描述'
          return (
            <button
              key={mode}
              type="button"
              aria-label={active ? title : photo ? '改为上传图片' : '改为文字描述这餐'}
              aria-pressed={active}
              disabled={isBusy}
              className={`inline-flex h-11 cursor-pointer items-center justify-center gap-2 rounded-lg text-[15px] transition-colors disabled:cursor-wait ${active ? 'bg-card font-semibold text-primary shadow-sm' : 'text-muted-foreground hover:text-primary'}`}
              onClick={() => photo ? setInputMode('image') : focusTextFallback()}
            >
              <Icon aria-hidden="true" className="size-[18px]" />
              {title}
            </button>
          )
        })}
      </div>
      {inputMode === 'image' ? <>
        <Card className="gap-0 border-border/70">
          <CardContent className="space-y-4">
            {imagePreviewUrl ? (
              <div className="relative overflow-hidden rounded-lg bg-muted">
                <img alt="已选择的餐食图片" className="max-h-56 w-full object-contain" src={imagePreviewUrl} />
                <Button aria-label="移除已选图片" className="absolute right-2 top-2 size-11 rounded-full bg-card/95 p-0 shadow-sm hover:bg-card" disabled={isBusy} onClick={clearSelectedImage} type="button" variant="secondary">
                  <X aria-hidden="true" className="size-5" />
                </Button>
              </div>
            ) : <>
              {!snapshot && <div className="flex flex-col items-center rounded-xl bg-accent/50 px-2 pt-3 pb-5 text-center">
                <MealIllustration className="w-[72%] max-w-56" />
                <h2 className="mt-2 text-lg font-semibold">拍张餐食照片</h2>
                <p className="mt-1 text-[13px] leading-5 text-muted-foreground">尽量拍全食物，方便估算份量。</p>
              </div>}
              <div className="grid grid-cols-[1fr_1.12fr] gap-2.5">
                <Button className="h-12 px-2 text-[15px] font-semibold" disabled={isBusy} onClick={() => cameraInputRef.current?.click()} type="button">
                  <Camera aria-hidden="true" className="size-5" />拍照
                </Button>
                <Button className="h-12 px-2 text-[15px] font-medium text-primary" disabled={isBusy} onClick={() => galleryInputRef.current?.click()} type="button" variant="outline">
                  <ImagePlus aria-hidden="true" className="size-[18px]" />从相册选择
                </Button>
              </div>
            </>}
          <input accept="image/jpeg,image/png,image/webp" aria-describedby={imageError ? 'meal-image-error' : 'meal-image-help'} aria-label="拍照上传" capture="environment" className="sr-only" disabled={isBusy} onChange={handleImageChange} ref={cameraInputRef} tabIndex={-1} type="file" />
          <input accept="image/jpeg,image/png,image/webp" aria-describedby={imageError ? 'meal-image-error' : 'meal-image-help'} aria-label="从相册选择上传" className="sr-only" disabled={isBusy} onChange={handleImageChange} ref={galleryInputRef} tabIndex={-1} type="file" />
            {!imagePreviewUrl && <p id="meal-image-help" className="text-center text-xs leading-5 text-muted-foreground">支持 JPG、PNG、WebP，最大 10 MB。</p>}
            {imageError && <Alert id="meal-image-error" variant="destructive"><CircleAlert aria-hidden="true" /><AlertTitle>本次图片分析未完成</AlertTitle><AlertDescription>{imageError}</AlertDescription></Alert>}
          </CardContent>
        </Card>
        <details className="group -mt-1 px-1 text-[13px] leading-5 text-muted-foreground">
          <summary className="flex min-h-11 cursor-pointer list-none items-center justify-center gap-1.5 rounded-lg [&::-webkit-details-marker]:hidden">
            <ShieldCheck aria-hidden="true" className="size-4 shrink-0 text-primary" />
            仅用于本次分析，完成或超时后删除
            <ChevronDown aria-hidden="true" className="size-4 shrink-0 transition-transform group-open:rotate-180" />
          </summary>
          <p className="px-3 pb-2">图片会由第三方视觉模型处理。本服务会在分析完成或超时后删除临时副本。</p>
        </details>
      </> : (
        <form className="space-y-4" noValidate onSubmit={handleSubmit}>
          <div className="rounded-2xl border border-border/80 bg-card p-4 [@media(max-height:520px)]:py-2 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/15">
            <Label className="text-[15px] font-semibold" htmlFor="meal-description">餐食描述</Label>
            <textarea
              aria-describedby={fieldError ? 'meal-description-error' : 'meal-description-hint'}
              aria-invalid={Boolean(fieldError)}
              className="mt-3 block min-h-28 w-full resize-y bg-transparent text-base leading-7 outline-none placeholder:text-muted-foreground disabled:opacity-60 [@media(max-height:520px)]:min-h-14 [@media(max-height:520px)]:mt-1"
              disabled={isBusy}
              data-grouped-field=""
              id="meal-description"
              onChange={(event) => setDescription(event.target.value)}
              placeholder="例如：水煮蛋一个，牛奶一杯"
              ref={textInputRef}
              value={description}
            />
            <div className="mt-2 flex min-h-11 items-center justify-between gap-3 border-t border-border/70 pt-1 text-[13px] text-muted-foreground [@media(max-height:520px)]:mt-0 [@media(max-height:520px)]:pt-0">
              <span id="meal-description-hint">写个数或份量，AI 会估算重量</span>
              {description && <button type="button" className="min-h-11 cursor-pointer rounded-md px-2 text-primary" disabled={isBusy} onClick={() => { setDescription(''); setFieldError(undefined); textInputRef.current?.focus() }}>清空</button>}
            </div>
            {fieldError && <p id="meal-description-error" className="mt-1 text-sm text-destructive">{fieldError}</p>}
          </div>
          <Button className="h-12 w-full text-base font-semibold" disabled={isBusy} type="submit">
            <Sparkles aria-hidden="true" className="size-[18px]" />{status === 'submitting' ? '正在分析…' : '开始分析'}
          </Button>
        </form>
      )}
      {progressStage ? <SafeProgressStages onRetry={isBusy ? undefined : retryAnalysis} stage={progressStage} /> : progress ? <Alert aria-live="polite" role="status"><RefreshCw aria-hidden="true" className={isBusy ? 'size-4 animate-spin motion-reduce:animate-none' : 'size-4'} /><AlertTitle>{progress}</AlertTitle></Alert> : null}
      {missingExpectedContent ? <Alert variant="destructive"><CircleAlert aria-hidden="true" /><AlertTitle>分析内容尚未同步</AlertTitle><AlertDescription className="space-y-3"><p>系统状态已更新，但问题或报告尚未加载。请重新加载本次分析。</p><Button className="h-11 w-full" onClick={() => { setStreamGeneration((generation) => generation + 1); if (snapshot) void refreshSnapshot(snapshot.thread_id) }} type="button" variant="outline"><RefreshCw aria-hidden="true" className="size-4" />重新加载分析结果</Button></AlertDescription></Alert> : null}
      {recovery ? <Alert variant={recoveryCode === 'OUTCOME_UNKNOWN' ? 'default' : 'destructive'}><CircleAlert aria-hidden="true" /><AlertTitle>{recovery.title}</AlertTitle><AlertDescription className="space-y-3"><p>{recovery.body}</p>{recoveryCode === 'OUTCOME_UNKNOWN' ? <Button className="h-11 w-full" onClick={startNewImageAnalysis} type="button" variant="outline">{recovery.action}</Button> : <Button className="h-11 w-full" onClick={recoveryCode === 'RUNTIME_FAILURE' || recoveryCode === 'CHECKPOINT_PERSIST_FAILED' ? retryAnalysis : focusTextFallback} type="button" variant="outline">{recovery.action}</Button>}</AlertDescription></Alert> : null}
      {waiting || report?.is_partial || report?.totals ? <div ref={resultRef} className="space-y-4">
      {waiting ? <Card aria-label="集中补充信息" className="space-y-3"><CardHeader><h2 className="flex items-center gap-2 text-xl font-semibold"><CircleAlert aria-hidden="true" className="size-5" />需要补充的信息</h2></CardHeader><CardContent className="space-y-3">{report.understood_items?.length ? <div className="space-y-1 text-sm"><h3 className="font-semibold">已理解的项目</h3>{report.understood_items.map((item) => <p key={item.item_id}>{displayFoodName(item.name)}{item.grams ? ` · ${item.grams}g` : ' · 份量待确认'}</p>)}</div> : null}{report.questions?.map((question) => <fieldset className="space-y-2" key={`${question.item_id}-${question.field}`}><legend className="text-sm font-medium">{question.message}</legend>{question.field === 'grams' || question.field === 'edible_portion' ? <div className="space-y-1"><Label htmlFor={`${question.item_id}-grams`}>{question.field === 'edible_portion' ? '实际食用的可食部克数' : '份量或克数'}</Label><Input className="h-11" id={`${question.item_id}-grams`} aria-describedby="meal-weight-help" onChange={(event) => setGramAnswers((current) => ({ ...current, [question.item_id]: event.target.value }))} placeholder={question.field === 'grams' ? '例如：1 个、半碗或 100 克' : '例如：100 克'} value={gramAnswers[question.item_id] ?? ''} /></div> : null}{question.field === 'preparation' ? <div className="space-y-1"><Label htmlFor={`${question.item_id}-preparation`}>明确做法的食物名称</Label><Input className="h-11" id={`${question.item_id}-preparation`} maxLength={200} onChange={(event) => setPreparationAnswers((current) => ({ ...current, [question.item_id]: event.target.value }))} placeholder="填写实际食物名称和做法" value={preparationAnswers[question.item_id] ?? ''} /></div> : null}{question.field === 'food' ? <div className="grid gap-2">{question.candidates.slice(0, 3).map((candidate) => <button aria-pressed={selectedCandidates[question.item_id] === candidate.food_id} className="min-h-11 cursor-pointer rounded-lg border border-input px-3 py-2 text-left text-sm transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 aria-pressed:border-primary aria-pressed:bg-primary/10" key={candidate.food_id} onClick={() => setSelectedCandidates((current) => ({ ...current, [question.item_id]: candidate.food_id }))} type="button">{displayFoodCandidate(candidate.label)}</button>)}</div> : null}</fieldset>)}{report.questions?.some(q => q.field === 'grams' || q.field === 'edible_portion') && <p className="text-[13px] text-muted-foreground" id="meal-weight-help">{report.questions?.some(q => q.field === 'grams') && '可填个数、碗数等份量。'}数字默认克；支持 g、kg、克、公斤、千克、公克、斤、市斤、两、市两。1 市斤＝500 克，1 市两＝50 克；每项最多 2000 克。</p>}{followupError ? <p className="text-sm text-destructive" role="alert">{followupError}</p> : null}<Button className="h-11 w-full" disabled={isBusy} onClick={submitClarification} type="button">提交补充信息</Button></CardContent></Card> : null}
      {report?.is_partial ? <Alert><CircleAlert aria-hidden="true" /><AlertTitle>{hasCalculatedItems ? '当前总量不完整' : '无法生成营养报告'}</AlertTitle><AlertDescription>{hasCalculatedItems ? <>以下项目未计入总量：{displayUnaccountedItems(report.unaccounted_items, report.understood_items)}。</> : <>未计入食物：{displayUnaccountedItems(report.unaccounted_items, report.understood_items)}。</>} 请补充食物名称、做法和份量后重新分析。</AlertDescription></Alert> : null}
      {(snapshot?.status === 'completed' || correctionPending) && report?.totals && canDisplayReport ? <div className="space-y-4">
        <Card aria-label="估算总热量" className="gap-3 border-primary/20 bg-accent py-5 [--card-spacing:--spacing(5)]"><CardContent className="px-4"><p className="text-sm font-medium text-muted-foreground">{report.is_partial ? '已计入项目的估算总热量' : '估算总热量'}</p><p className="mt-0.5 flex items-baseline gap-1 tabular-nums"><span className="text-3xl font-bold leading-9 text-foreground">{report.totals.energy_kcal}</span><span className="text-[13px] font-medium text-muted-foreground">kcal</span></p><p className="mt-1 text-[13px] leading-5 text-muted-foreground">热量和营养值由 AI 按本次份量估算。请核对食物和克数。</p></CardContent></Card>
        <Card aria-label="食物明细" className="gap-2 pt-2">
          <CardHeader className="flex min-h-11 items-center justify-between">
            <h2 className="text-base font-semibold leading-6">食物明细</h2>
            {!savedRecordId && editableFoods.length > 0 && (
              <Button variant="ghost" type="button" className="-mr-2 h-11 gap-1.5 px-2 text-primary" disabled={isBusy}
                aria-expanded={editingFood} onClick={() => { setFollowupError(''); setEditingFood(!editingFood) }}>
                {!editingFood && <Pencil aria-hidden="true" className="size-4" />}
                {editingFood ? '取消' : '调整食物'}
              </Button>
            )}
          </CardHeader>
          <CardContent className="space-y-2">
            {editingFood ? (
              <FoodCorrectionForm foods={editableFoods} disabled={isBusy} error={followupError}
                onCancel={() => { setEditingFood(false); setFollowupError('') }}
                onApply={(corrections) => void submitFollowup({ corrections })} />
            ) : <>
            {correctionPending && <p role="status" className="text-sm text-primary">正在更新营养估算…</p>}
            {followupError && <p role="alert" className="text-sm text-destructive">{followupError}</p>}
              {report.items?.map((item) => {
                const foodKey = item.item_id ?? `${item.name}-${item.grams}`
                const expanded = expandedFoodItems[foodKey] === true
                return <article key={foodKey}><button aria-expanded={expanded} className={`flex w-full items-center justify-between rounded-lg border border-border p-2.5 text-left transition-colors hover:bg-muted/50 ${expanded ? 'rounded-b-none bg-muted/50' : ''}`} onClick={() => setExpandedFoodItems((current) => ({ ...current, [foodKey]: !expanded }))} type="button"><div className="min-w-0 flex-1"><h3 className="truncate text-[14px] font-medium leading-5 text-foreground">{displayFoodName(item.name)}</h3><p className="mt-0.5 tabular-nums text-[12px] leading-5 text-muted-foreground">{item.grams}g · {item.energy_kcal} kcal</p></div><div className="ml-2 flex shrink-0 items-center gap-2">{item.is_estimated ? <Badge className="text-[10px] font-medium" variant="outline">估算重量</Badge> : null}<Badge className="text-[10px] font-medium" variant="outline">蛋白 {item.protein_g ?? '—'}g</Badge>{expanded ? <ChevronUp aria-hidden="true" className="size-4 text-muted-foreground" /> : <ChevronDown aria-hidden="true" className="size-4 text-muted-foreground" />}</div></button>{expanded ? <div className="grid grid-cols-3 gap-2 rounded-b-lg border-x border-b border-border px-2.5 py-2 text-center"><div><p className="text-[11px] text-muted-foreground">蛋白质</p><p className="tabular-nums text-[13px] font-semibold text-foreground">{item.protein_g ?? '—'}g</p></div><div><p className="text-[11px] text-muted-foreground">脂肪</p><p className="tabular-nums text-[13px] font-semibold text-foreground">{item.fat_g ?? '—'}g</p></div><div><p className="text-[11px] text-muted-foreground">碳水</p><p className="tabular-nums text-[13px] font-semibold text-foreground">{item.carbohydrate_g ?? '—'}g</p></div></div> : null}</article>
              })}
            </>}
          </CardContent>
        </Card>
        <MacroComposition totals={report.totals} />
        <div aria-label="报告操作" className="space-y-2">
          {!report.is_partial && !editingFood && (
            <MealSaveCard key={snapshot?.thread_id} form={saveForm} recordId={savedRecordId} saving={savingRecord}
              disabled={isBusy} error={saveError} onSave={confirmSave} />
          )}
          <div className="flex items-center justify-center gap-2 text-muted-foreground">
            <Button className="h-11 gap-1.5" disabled={isBusy} onClick={startNewImageAnalysis} type="button" variant="ghost">
              <RefreshCw aria-hidden="true" className="size-4" />重新分析
            </Button>
            <span className="h-3.5 w-px bg-border" aria-hidden="true" />
            <Button className="h-11 gap-1.5 hover:text-destructive" disabled={isBusy} onClick={() => { setDeleteError(''); setDeleteOpen(true) }} type="button" variant="ghost">
              <Trash2 aria-hidden="true" className="size-4" />删除
            </Button>
          </div>
          <p className="text-center text-[13px] leading-5 text-muted-foreground">{report.disclaimer || '本结果仅供一般饮食参考，不替代医疗建议。'}</p>
        </div>
      </div> : null}
      </div> : null}
      <AlertDialog open={deleteOpen} onOpenChange={(open) => { if (status !== 'deleting') setDeleteOpen(open) }}><AlertDialogContent><AlertDialogHeader><AlertDialogTitle>删除这次分析？</AlertDialogTitle><AlertDialogDescription>这会停止当前分析和事件流。数据将在 24 小时内删除。此操作无法撤销。</AlertDialogDescription></AlertDialogHeader>{deleteError ? <p className="text-sm text-destructive" role="alert">{deleteError}</p> : null}<AlertDialogFooter><AlertDialogCancel disabled={status === 'deleting'}>保留这次分析</AlertDialogCancel><AlertDialogAction disabled={status === 'deleting'} onClick={() => void confirmDeletion()} variant="destructive">{status === 'deleting' ? '正在提交删除…' : '确认删除'}</AlertDialogAction></AlertDialogFooter></AlertDialogContent></AlertDialog>
    </section>
  )
}
