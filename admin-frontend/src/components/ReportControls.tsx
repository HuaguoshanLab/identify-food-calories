import { ChevronLeft, ChevronRight, RotateCcw, SlidersHorizontal } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'

export type DateRange = { occurred_after?: string; occurred_before?: string }

export function DateFields({ range, change, required }: {
  range: DateRange; change: (dates: DateRange) => void; required?: boolean
}) {
  function update(date: string, start: boolean) {
    if (!date && required) return
    const lower = date ? date + 'T00:00:00.000Z' : undefined
    const upper = date ? date + 'T23:59:59.999999Z' : undefined
    const dates = {
      occurred_after: start ? lower : range.occurred_after,
      occurred_before: start ? range.occurred_before : upper,
    }
    if (dates.occurred_before && dates.occurred_after && Date.parse(dates.occurred_before) < Date.parse(dates.occurred_after)) {
      change({ occurred_after: lower, occurred_before: upper })
    } else change(dates)
  }
  return <>
    <label>UTC 起始<input aria-label="UTC 起始" type="date" required={required} value={range.occurred_after?.slice(0, 10) ?? ''} onChange={e => update(e.target.value, true)} /></label>
    <label>UTC 结束<input aria-label="UTC 结束" type="date" required={required} value={range.occurred_before?.slice(0, 10) ?? ''} onChange={e => update(e.target.value, false)} /></label>
  </>
}

export function FilterText({ label, placeholder, value, change, list, maxLength = 80, model }: {
  label: string; placeholder: string; value?: string; list?: string; maxLength?: number
  model?: boolean; change: (value: string) => void
}) {
  const [draft, setDraft] = useState(value ?? '')
  const invalid = model && !!draft.trim() && !/^[^:]+:[^:]+$/.test(draft.trim())
  const callback = useRef(change)
  useEffect(() => { callback.current = change }, [change])
  useEffect(() => {
    if (invalid || draft.trim() === (value ?? '')) return
    const timer = setTimeout(() => callback.current(draft.trim()), 320)
    return () => clearTimeout(timer)
  }, [draft, value, invalid])
  return <label>{label}
    <input type="search" aria-label={label} list={list} placeholder={placeholder} value={draft} maxLength={maxLength}
      onChange={e => setDraft(e.target.value)} aria-invalid={!!invalid} />
    {invalid && <span className="text-xs text-red-700" role="alert">请按“服务商:模型”填写</span>}
  </label>
}

export function Filters({ label, reset, children, more, count }: {
  label: string; reset: () => void; children: ReactNode; more: ReactNode; count: number
}) {
  const [open, setOpen] = useState(false)
  const [resetKey, setResetKey] = useState(0)
  return <section className="filter-panel" aria-label={label}>
    <div className="field-grid" key={resetKey}>
      {children}
      <div className="flex flex-wrap items-center gap-1">
        <button className="btn" aria-expanded={open} onClick={() => setOpen(!open)}><SlidersHorizontal aria-hidden="true" />更多筛选{count > 0 && ` (${count})`}</button>
        <button className="btn btn-quiet" onClick={() => { setResetKey(key => key + 1); reset() }}><RotateCcw aria-hidden="true" />重置</button>
      </div>
    </div>
    <div hidden={!open}><div key={resetKey} className="field-grid border-t pt-4">{more}</div></div>
  </section>
}

export function Pager({ label, page, totalPages, busy, next, go, children }: {
  label: string; page: number; totalPages?: number; busy: boolean; next: boolean; go: (page: number) => void; children: ReactNode
}) {
  return <div className="pager">
    <span aria-live="polite">{busy ? '正在加载…' : children}</span>
    <nav aria-label={label} className="flex items-center gap-2 tabular-nums">
      <button aria-label="上一页" className="btn" disabled={busy || page <= 1} onClick={() => go(page - 1)}><ChevronLeft /></button>
      <span aria-current="page" className="rounded-md bg-muted px-2.5 py-1 font-semibold text-primary">{page}</span>
      {totalPages !== undefined && <span>/ {totalPages}</span>}
      <button aria-label="下一页" className="btn" disabled={busy || !next} onClick={() => go(page + 1)}><ChevronRight /></button>
    </nav>
  </div>
}
