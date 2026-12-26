import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'

const options = ['换一份', '清淡一些', '自定义'] as const

export function MealSwapForm({ label, busy, error, onSubmit }: {
  label: string
  busy: boolean
  error: string
  onSubmit: (text: string) => void
}) {
  const [choice, setChoice] = useState<typeof options[number]>('换一份')
  const [custom, setCustom] = useState('')
  const panel = useRef<HTMLFormElement>(null)
  const customInput = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (choice === '自定义') customInput.current?.focus({ preventScroll: true })
    panel.current?.scrollIntoView?.({ block: 'nearest' })
  }, [choice])
  const request = choice === '自定义' ? custom.trim() : choice === '清淡一些' ? '换清淡一些' : choice
  return (
    <form ref={panel} className="scroll-mb-4 space-y-3 rounded-xl bg-muted/60 p-3" aria-label={`调整${label}`}
      onSubmit={(event) => { event.preventDefault(); if (request && !busy) onSubmit(label + request) }}>
      <div className="grid grid-cols-3 gap-2">
        {options.map(option => (
          <button type="button" key={option} disabled={busy} aria-pressed={choice === option} onClick={() => setChoice(option)}
            className="min-h-11 rounded-lg border bg-card text-[13px] font-medium transition-colors hover:border-primary/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 aria-pressed:border-primary aria-pressed:bg-accent aria-pressed:text-primary">
            {option}
          </button>
        ))}
      </div>
      {choice === '自定义' && (
        <div className="space-y-2">
          <Label htmlFor="swap-request">{label}要求</Label>
          <textarea ref={customInput} id="swap-request" className="block min-h-20 w-full resize-y rounded-lg border border-input bg-card p-3 text-base focus-visible:ring-2 focus-visible:ring-ring"
            maxLength={500 - label.length} disabled={busy} placeholder="例如，想吃鸡肉，多加蔬菜" value={custom} onChange={e => setCustom(e.target.value)} />
          <p className="text-xs leading-5 text-muted-foreground">仅本次的要求不会长期保存。明确的长期偏好会保存。</p>
        </div>
      )}
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      <Button type="submit" className="h-11 w-full" disabled={!request || busy}>{busy ? '正在调整…' : `确认更换${label}`}</Button>
    </form>
  )
}
