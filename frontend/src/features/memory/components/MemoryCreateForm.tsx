import { useRef, useState, type FormEvent } from 'react'

import { useAuth } from '@/auth/useAuth'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { createMemory, type Memory, type MemoryCategory } from '../api/client'

const choices = [
  { value: 'avoidance', label: '忌口', examples: ['不吃香菜', '不吃辣', '不吃花生'] },
  { value: 'stable_preference', label: '口味', examples: ['清淡', '少油', '微辣'] },
  { value: 'goal', label: '饮食目标', examples: ['减脂', '增肌', '维持体重'] },
] as const

type Props = {
  memories: Memory[]
  onCancel: () => void
  onSaved: (memory: Memory) => void
}

export function MemoryCreateForm({ memories, onCancel, onSaved }: Props) {
  const { request } = useAuth()
  const [category, setCategory] = useState<MemoryCategory>('avoidance')
  const [value, setValue] = useState('')
  const [preset, setPreset] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const attempt = useRef<string | null>(null)
  const selected = choices.find(item => item.value === category)!
  const text = value.trim().replace(/\s+/g, ' ')
  const duplicate = memories.some(item => item.category === category && item.canonical_text === text)

  function change(next: string, picked = false) {
    setPreset(picked)
    setValue(next)
    attempt.current = null
    setError('')
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!text || pending || duplicate) return
    setPending(true)
    setError('')
    try {
      attempt.current ??= crypto.randomUUID()
      const saved = await createMemory(request, category, text, attempt.current)
      onSaved(saved)
    } catch {
      setError('暂时无法保存，请重试。')
      setPending(false)
    }
  }

  return (
    <form aria-label="添加偏好" onSubmit={submit} className="space-y-4 rounded-2xl border border-border/70 bg-card p-4">
      <fieldset className="min-w-0" disabled={pending}>
        <legend className="mb-2 text-sm font-semibold">偏好类型</legend>
        <div className="grid grid-cols-3 gap-1 rounded-2xl bg-muted p-1">
          {choices.map(item => (
            <label key={item.value} className="relative">
              <input type="radio" className="peer absolute inset-0 size-full cursor-pointer opacity-0" name="category" value={item.value} checked={category === item.value}
                onChange={() => { setCategory(item.value); change(preset ? '' : value) }} />
              <span className="flex min-h-11 items-center justify-center rounded-xl text-sm font-medium peer-checked:bg-primary peer-checked:text-primary-foreground peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2">
                {item.label}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <div className="space-y-2">
        <Label htmlFor="new-preference">偏好内容</Label>
        <textarea id="new-preference" rows={3} maxLength={1000} disabled={pending} value={value} onChange={e => change(e.target.value)}
          aria-describedby="preference-help" aria-invalid={duplicate} placeholder={'例如，' + selected.examples[0]}
          className="block w-full resize-y rounded-xl border border-input p-3 text-base leading-6 placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring" />
        {(!text || preset) && <div className="flex flex-wrap gap-2">
          {selected.examples.map(example => <button key={example} type="button" disabled={pending}
            className="min-h-11 rounded-xl bg-accent px-3 text-sm font-medium text-primary active:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => change(example, true)}>{example}</button>)}
        </div>}
        <p className="text-[13px] leading-5 text-muted-foreground" id="preference-help">
          {category === 'goal' ? '只记录长期目标，不会修改个人资料中的热量目标。' : '每次添加一条长期偏好。仅限今天的要求，请在分析或调整餐单时说明。'}
        </p>
      </div>
      {(duplicate || error) && <p className="text-sm text-destructive" role="alert">{duplicate ? '这条偏好已存在，无需重复添加。' : error}</p>}
      <div className="grid grid-cols-[1fr_2fr] gap-3">
        <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>取消</Button>
        <Button type="submit" disabled={!text || pending || duplicate}>{pending ? '正在保存…' : '保存偏好'}</Button>
      </div>
    </form>
  )
}
