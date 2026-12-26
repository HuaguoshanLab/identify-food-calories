import { Dialog } from '@base-ui/react/dialog'
import { ArrowLeftToLine, ArrowRightToLine, ArrowUpRight, LoaderCircle, PencilLine, X } from 'lucide-react'
import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'

import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { scrollToPageContent } from '@/layouts/scrollToPageContent'
import { slotLabels } from '../format'
import type { PlanMeal } from '../api/report'

type Props = {
  text: string
  error: string
  busy: boolean
  hidden: boolean
  updatedSlot?: PlanMeal['slot']
  onTextChange: (value: string) => void
  onSubmit: () => void
}

type Drag = {
  id: number
  x: number
  y: number
  startX: number
  startY: number
  width: number
  height: number
}

const clamp = (value: number) => Math.max(0, Math.min(1, value))

function useBallPosition() {
  const [position, move] = useState({ x: 0, y: 1 })
  const drag = useRef<Drag | null>(null)
  const moved = useRef(false)

  function begin(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || !event.isPrimary) return
    const button = event.currentTarget
    const area = button.parentElement!.getBoundingClientRect()
    const rect = button.getBoundingClientRect()
    moved.current = false
    drag.current = {
      id: event.pointerId,
      x: event.clientX, y: event.clientY,
      startX: rect.left - area.left, startY: rect.top - area.top,
      width: Math.max(1, area.width - rect.width), height: Math.max(1, area.height - rect.height),
    }
    button.setPointerCapture?.(event.pointerId)
  }

  function update(event: PointerEvent<HTMLButtonElement>) {
    const start = drag.current
    if (!start || start.id !== event.pointerId) return
    const dx = event.clientX - start.x
    const dy = event.clientY - start.y
    if (!moved.current && Math.hypot(dx, dy) < 6) return
    moved.current = true
    move({ x: clamp((start.startX + dx) / start.width), y: clamp((start.startY + dy) / start.height) })
  }

  function end(event: PointerEvent<HTMLButtonElement>) {
    if (drag.current?.id === event.pointerId) drag.current = null
  }

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const delta = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
    if (!Object.hasOwn(delta, event.key)) return
    event.preventDefault()
    const [dx, dy] = delta[event.key as keyof typeof delta]
    move(({ x, y }) => ({ x: clamp(x + dx / 10), y: clamp(y + dy / 10) }))
  }

  // 用可移动距离的比例定位。浏览器旋转或改变窗口大小后，圆球仍在原来的相对位置。
  const left = `${position.x * 100}%`
  const top = `${position.y * 100}%`
  return {
    moved,
    right: position.x >= 0.5,
    switchSide: () => move(({ x, y }) => ({ x: x >= 0.5 ? 0 : 1, y })),
    buttonProps: {
      style: { left, top, transform: `translate(-${left}, -${top})` },
      onPointerDown: begin, onPointerMove: update, onPointerUp: end,
      onPointerCancel: end, onLostPointerCapture: end, onKeyDown,
    },
  }
}

export function PlanAdjustment({ text, error, busy, hidden, updatedSlot, onTextChange, onSubmit }: Props) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const destination = useRef<HTMLElement | null>(null)
  const ball = useBallPosition()
  const SideIcon = ball.right ? ArrowLeftToLine : ArrowRightToLine

  if (hidden) return null

  function viewMeal(slot: PlanMeal['slot']) {
    destination.current = document.getElementById(`meal-${slot}-title`)
    setOpen(false)
  }

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <div className="pointer-events-none absolute right-4 left-2 top-[calc(var(--tab-header-height)+env(safe-area-inset-top)+0.75rem)] bottom-[calc(var(--tab-space)+1rem)] z-10">
        <Button {...ball.buttonProps} ref={trigger} type="button" size="icon-lg" variant="ghost"
          aria-label="更多调整" title="更多调整，可拖动或用方向键移动"
          aria-haspopup="dialog" aria-expanded={open} aria-describedby="plan-ball-help"
          className="pointer-events-auto absolute touch-none cursor-grab rounded-full border-0 text-primary hover:bg-transparent active:cursor-grabbing dark:hover:bg-transparent"
          onClick={event => {
            // 指针拖动结束也会触发 click，键盘和辅助技术的点击不受影响。
            if (event.detail && ball.moved.current) return
            destination.current = null
            setOpen(true)
          }}>
          <span className="pointer-events-none grid size-10 place-items-center rounded-full bg-card shadow-md ring-1 ring-primary/10 transition-colors group-hover/button:bg-accent group-active/button:bg-accent">
            {busy ? <LoaderCircle aria-hidden="true" className="size-5 motion-safe:animate-spin" /> : <PencilLine aria-hidden="true" className="size-5" />}
          </span>
        </Button>
        <span id="plan-ball-help" className="sr-only">可拖动或用方向键移动，点击打开调整窗。</span>
      </div>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-50 bg-foreground/25" />
        <Dialog.Popup initialFocus={input} finalFocus={() => {
          const title = destination.current
          if (title) scrollToPageContent(title.closest('[data-slot="card"]') ?? title)
          return title ?? trigger.current
        }} className="fixed top-1/2 left-1/2 z-50 max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-96 -translate-x-1/2 -translate-y-1/2 overflow-y-auto overscroll-contain rounded-2xl border bg-popover px-4 pt-2 pb-4 text-popover-foreground shadow-xl outline-none">
          <div className="mb-3 flex items-center gap-2">
            <Dialog.Title className="mr-auto text-lg font-semibold">更多调整</Dialog.Title>
            <Button type="button" variant="ghost" className="gap-1 px-1.5 text-[13px] text-muted-foreground" onClick={ball.switchSide}>
              <SideIcon aria-hidden="true" />{ball.right ? '浮球靠左' : '浮球靠右'}
            </Button>
            <Dialog.Close render={<Button type="button" variant="ghost" size="icon" />} aria-label="收起调整窗" className="-mr-2">
              <X aria-hidden="true" className="size-5" />
            </Dialog.Close>
          </div>
          <form className="space-y-3" onSubmit={event => {
            event.preventDefault()
            if (!busy) onSubmit()
          }}>
            <div className="space-y-2">
              <Label htmlFor="plan-adjustment">告诉我们想换什么</Label>
              <textarea id="plan-adjustment" ref={input} value={text} maxLength={500} readOnly={busy}
                aria-invalid={Boolean(error)} aria-describedby={error ? 'plan-adjustment-error' : 'plan-adjustment-help'}
                className="block min-h-24 w-full resize-y rounded-lg border border-input bg-card px-3 py-2 text-base leading-6 placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/30"
                placeholder="例如，午餐想吃鸡肉" onChange={event => onTextChange(event.target.value)} />
            </div>
            <Dialog.Description id="plan-adjustment-help" className="text-[13px] leading-5 text-pretty text-muted-foreground">
              本次要求只用于今天的餐单。明确的长期偏好会保存。
            </Dialog.Description>
            {error && <p className="text-[13px] leading-5 text-destructive" id="plan-adjustment-error" role="alert">{error}</p>}
            <div className="flex gap-2">
              {updatedSlot && !busy && !error && !text && (
                <Button className="flex-1 gap-1 px-2 text-primary" variant="secondary" type="button" onClick={() => viewMeal(updatedSlot)}>
                  查看新{slotLabels[updatedSlot]}<ArrowUpRight aria-hidden="true" />
                </Button>
              )}
              <Button className="flex-1 aria-disabled:opacity-50" aria-disabled={busy} type="submit">
                {busy ? '正在提交调整…' : '提交调整'}
              </Button>
            </div>
          </form>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
