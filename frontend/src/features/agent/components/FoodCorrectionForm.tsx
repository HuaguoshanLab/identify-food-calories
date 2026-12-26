import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

type Food = { id: string; name: string; label: string; grams: string }
type Corrections = Record<string, { grams?: string; name?: string } | { exclude: true }>

type EditorProps = {
  foods: Food[]
  disabled: boolean
  error: string
  onCancel: () => void
  onApply: (changes: Corrections) => void
}

export function FoodCorrectionForm({ foods, disabled, error, onCancel, onApply }: EditorProps) {
  const [names, setNames] = useState<Record<string, string>>({})
  const [weights, setWeights] = useState<Record<string, string>>({})
  const [excluded, setExcluded] = useState<Record<string, boolean>>({})
  const [useText, setUseText] = useState(false)
  const [text, setText] = useState('')
  const [validation, setValidation] = useState('')

  function apply() {
    const changes: Corrections = {}
    if (useText) {
      const command = text.trim()
      const targets = foods.filter((food) => command.includes(food.name) || command.includes(food.label))
      if (!targets.length) return setValidation('请写明要调整的食物名称。')
      if (targets.length > 1) return setValidation('匹配到多项食物，请切换到按项调整。')
      const target = targets[0]
      const label = command.includes(target.name) ? target.name : target.label
      // Keep the full unit suffix so the weight validator can reject unsafe conversions.
      const grams = command.slice(command.indexOf(label) + label.length).trim().replace(/^(?:改为|改成|调整为)\s*/, '')
      if (!grams && !command.includes('排除')) return setValidation('请写明新的重量，或写“排除”加食物名称。')
      changes[target.id] = command.includes('排除') ? { exclude: true } : { grams }
    } else {
      for (const food of foods) {
        const name = (names[food.id] ?? food.label).trim()
        const grams = (weights[food.id] ?? food.grams).trim()
        if (excluded[food.id]) changes[food.id] = { exclude: true }
        else if (!name) return setValidation(`请填写${food.label}的名称和做法。`)
        else if (!grams) return setValidation(`请填写${food.label}的重量。`)
        else if (name !== food.label || grams !== food.grams) {
          changes[food.id] = {
            ...(name !== food.label && { name }),
            ...(grams !== food.grams && { grams }),
          }
        }
      }
    }
    if (!Object.keys(changes).length) return onCancel()
    setValidation('')
    onApply(changes)
  }

  return (
    <form aria-label="调整食物" className="space-y-3" onSubmit={(event) => { event.preventDefault(); apply() }}>
      {useText ? <div className="space-y-2">
        <Label htmlFor="meal-correction">修正或排除项目</Label>
        <Input id="meal-correction" value={text} disabled={disabled} onChange={(event) => setText(event.target.value)} placeholder="输入要修改的食物和重量" />
        <p className="break-words text-[13px] text-muted-foreground">例如「{foods[0].label}改为 100 克」或「排除{foods[0].label}」</p>
      </div> : <>
        <p className="text-[13px] leading-5 text-muted-foreground">只改重量会按原份量换算。修改食物名称或做法后，AI 会按当前重量重新估算。</p>
        {foods.map((food) => (
        <div key={food.id} className="flex items-center gap-2">
          <Input className={`flex-1 px-2 ${excluded[food.id] ? 'line-through' : ''}`}
            aria-label={`${food.label}名称和做法`} placeholder="食物与做法" maxLength={200}
            value={names[food.id] ?? food.label} disabled={disabled || excluded[food.id]}
            onChange={(event) => setNames({ ...names, [food.id]: event.target.value })} />
          <label className="flex items-center gap-1">
            <Input className="w-16 px-2 text-right tabular-nums" aria-label={`${food.label}重量（克）`} inputMode="decimal"
              value={weights[food.id] ?? food.grams} onFocus={(event) => event.target.select()}
              disabled={disabled || excluded[food.id]} onChange={(event) => setWeights({ ...weights, [food.id]: event.target.value })} />
            克
          </label>
          <Button className="h-11 px-2 text-muted-foreground" variant="ghost" type="button" disabled={disabled}
            aria-label={`${excluded[food.id] ? '恢复' : '排除'}${food.label}`}
            onClick={() => setExcluded({ ...excluded, [food.id]: !excluded[food.id] })}>
            {excluded[food.id] ? '恢复' : '排除'}
          </Button>
        </div>
        ))}
      </>}
      {(validation || error) && <p className="text-sm text-destructive" role="alert">{validation || error}</p>}
      <div className="flex items-center justify-between gap-1 border-t pt-3">
        <Button type="button" variant="ghost" className="h-11 px-1 text-primary" disabled={disabled}
          onClick={() => { setValidation(''); setUseText(!useText) }}>{useText ? '按项调整' : '文字修正'}</Button>
        <Button type="submit" className="h-11 px-4" disabled={disabled}>应用修正</Button>
      </div>
    </form>
  )
}
