import { useState } from 'react'
import { Check, CircleAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

type Candidate = { food_id: string; catalog_version: string; label: string }
export type ClarificationQuestion = {
  item_id: string
  field: 'grams' | 'food' | 'preparation' | 'edible_portion'
  message: string
  candidates: Candidate[]
  can_accept_estimate?: boolean
  can_set_grams?: boolean
}
type Draft = { name?: string; grams?: string; candidate?: string; accept?: boolean }
type Answer = { accept_estimate: true } | { grams: string } | { name: string; grams?: string } |
  { candidate_id: string; catalog_version: string }
type Props = {
  questions: ClarificationQuestion[]
  understood?: Array<{ item_id: string; name: string; grams: string | null; is_estimated?: boolean }>
  items?: Array<{ item_id?: string; grams: string; energy_kcal?: string }>
  displayName: (name: string) => string
  disabled: boolean
  error: string
  onSubmit: (answers: Record<string, Answer>) => void
}

function makeAnswer(question: ClarificationQuestion, draft: Draft): Answer | undefined {
  if (question.can_accept_estimate && draft.accept) return { accept_estimate: true }
  if (question.field === 'food') {
    const choice = question.candidates.find(c => c.food_id === draft.candidate)
    if (choice) return { candidate_id: choice.food_id, catalog_version: choice.catalog_version }
    return
  }
  const grams = draft.grams?.trim()
  if (question.field === 'preparation') {
    const name = draft.name?.trim()
    if (name) return { name, ...(question.can_set_grams && grams ? { grams } : {}) }
    if (!question.can_accept_estimate || !question.can_set_grams) return
  }
  if (grams) return { grams }
}

export function ClarificationCard({ questions, understood, items, displayName, disabled, error, onSubmit }: Props) {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [incomplete, setIncomplete] = useState(false)
  const review = questions.some(q => q.can_accept_estimate)
  function update(id: string, next: Draft) {
    setDrafts(prev => ({ ...prev, [id]: { ...prev[id], accept: false, ...next } }))
  }
  function submit() {
    const answers: Record<string, Answer> = Object.create(null)
    for (const q of questions) {
      const answer = makeAnswer(q, drafts[q.item_id] ?? {})
      if (!answer) { setIncomplete(true); return }
      answers[q.item_id] = answer
    }
    setIncomplete(false)
    onSubmit(answers)
  }
  return (
    <Card aria-label="集中补充信息" className="gap-3">
      <CardHeader>
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <CircleAlert aria-hidden="true" className="size-5 text-primary" />
          {review ? '核对这餐的估算' : '需要补充的信息'}
        </h2>
      </CardHeader>
      <CardContent>
        <form className="space-y-4" onSubmit={event => { event.preventDefault(); submit() }}>
          {!!understood?.length && <div className="space-y-1 rounded-xl bg-muted/60 p-3 text-sm">
            <h3 className="font-semibold">已理解的项目</h3>
            {understood.map(item => <p className="wrap-anywhere" key={item.item_id}>
              {displayName(item.name)} · {item.grams ? `${item.is_estimated ? '约 ' : ''}${item.grams}g` : '份量待确认'}
            </p>)}
          </div>}
          {questions.map((q, index) => {
            const id = q.item_id
            const draft = drafts[id] ?? {}
            const item = items?.find(i => i.item_id === id)
            const inputId = 'meal-answer-' + index
            const weight = q.field === 'grams' || q.field === 'edible_portion'
            const needsAnswer = incomplete && !makeAnswer(q, draft)
            return (
              <fieldset key={id} className="min-w-0 space-y-2" disabled={disabled}>
                <legend className="mb-2 w-full text-sm leading-6 font-medium wrap-anywhere">{q.message}</legend>
                {q.can_accept_estimate && item && (
                  <Button className="h-auto min-h-11 w-full whitespace-normal" type="button"
                    aria-pressed={!!draft.accept} variant={draft.accept ? 'default' : 'outline'}
                    onClick={() => update(id, { accept: !draft.accept, name: '', grams: '' })}>
                    {draft.accept && <Check aria-hidden="true" />}
                    保留估算 {item.grams} 克{item.energy_kcal && ` · ${item.energy_kcal} 千卡`}
                  </Button>
                )}
                {q.field === 'preparation' && <div className="space-y-1">
                  <Label htmlFor={inputId + '-name'}>{q.can_accept_estimate ? '或修改名称和做法' : '明确做法的食物名称'}</Label>
                  <Input className="h-11" id={inputId + '-name'} maxLength={200} placeholder="例如 清蒸鲈鱼，不加油"
                    value={draft.name ?? ''} onChange={e => update(id, { name: e.target.value })} />
                </div>}
                {(weight || q.can_set_grams) && <div className="space-y-1">
                  <Label htmlFor={inputId + '-weight'}>
                    {q.can_set_grams ? '可同时填写实际重量（选填）'
                      : q.field === 'edible_portion' ? '实际食用的可食部克数'
                        : q.can_accept_estimate ? '或填写实际份量' : '份量或克数'}
                  </Label>
                  <Input className="h-11" id={inputId + '-weight'} aria-describedby="meal-weight-help"
                    value={draft.grams ?? ''} onChange={e => update(id, { grams: e.target.value })}
                    placeholder={q.field === 'grams' ? '例如 1 个、半碗或 100 克' : '例如 100 克'} />
                </div>}
                {q.field === 'food' && <div className="grid gap-2">{q.candidates.slice(0, 3).map(c => {
                  const name = c.label.replace(/(?:（[^）]+）|\([^)]+\))$/, '').trim()
                  const localized = displayName(name)
                  return <Button key={c.food_id} className="h-auto min-h-11 whitespace-normal wrap-anywhere"
                    aria-pressed={draft.candidate === c.food_id} variant={draft.candidate === c.food_id ? 'default' : 'outline'}
                    type="button" onClick={() => update(id, { candidate: c.food_id })}>
                    {localized === name ? c.label : localized}
                  </Button>
                })}</div>}
                {needsAnswer && <p role="alert" className="text-sm text-destructive">
                  {q.can_accept_estimate ? '请确认估算或填写实际情况。' : '请补充这一项。'}
                </p>}
              </fieldset>
            )
          })}
          {questions.some(q => q.field === 'grams' || q.field === 'edible_portion' || q.can_set_grams) &&
            <p className="text-[13px] leading-5 text-muted-foreground" id="meal-weight-help">
              {questions.some(q => q.field === 'grams') && '可填个数、碗数等份量。'}数字默认克，支持 g、kg、克、公斤、千克、公克、斤、市斤、两、市两。每项最多 2000 克。
            </p>}
          {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
          <Button className="h-11 w-full" disabled={disabled} type="submit">{disabled ? '正在应用补充信息…' : '提交补充信息'}</Button>
        </form>
      </CardContent>
    </Card>
  )
}
