import { ChevronRight, Plus, SlidersHorizontal } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { useAuth } from '@/auth/useAuth'
import { Button, buttonVariants } from '@/components/ui/button'
import { routePaths } from '@/routePaths'
import { MemoryCreateForm } from './MemoryCreateForm'
import { listMemories, type Memory } from '../api/client'

const label = { goal: '目标', avoidance: '忌口', stable_preference: '口味' }
const source = { user_statement: '用户直接表达', model_inference: '已确认推测', user_maintained: '用户手动维护' }

export function MemoryManagementPage() {
  const { user } = useAuth()
  return <MemoryList key={user?.id} />
}

function MemoryList() {
  const { request } = useAuth()
  const [adding, setAdding] = useState(false)
  const [saved, setSaved] = useState(false)
  const [memories, setMemories] = useState<Memory[]>()
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    void listMemories(request).then(items => {
      if (active) setMemories(items)
    }).catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [request, attempt])

  if (failed) return (
    <div className="space-y-3">
      <p className="text-sm text-destructive" role="alert">暂时无法加载记忆。</p>
      <Button variant="outline" onClick={() => { setFailed(false); setAttempt(value => value + 1) }}>重新尝试</Button>
    </div>
  )
  if (!memories) return <p role="status" className="text-sm text-muted-foreground">正在加载…</p>
  const addButton = <Button type="button" className="shrink-0" onClick={() => { setSaved(false); setAdding(true) }}>
    <Plus aria-hidden="true" />添加偏好
  </Button>
  return (
    <section className="space-y-4">
      {adding ? (
        <MemoryCreateForm memories={memories} onCancel={() => setAdding(false)} onSaved={memory => {
          setMemories([memory, ...memories.filter(item => item.id !== memory.id)])
          setAdding(false)
          setSaved(true)
        }} />
      ) : memories.length === 0 ? (
        <div className="rounded-2xl border border-border/70 bg-card p-5 text-center">
          <span className="mx-auto mb-3 grid size-12 place-items-center rounded-2xl bg-accent text-primary">
            <SlidersHorizontal aria-hidden="true" className="size-6" />
          </span>
          <h2 className="font-semibold">还没有长期偏好</h2>
          <p className="mt-1 text-sm leading-6 text-muted-foreground">可以手动添加忌口、口味和饮食目标，也可以在分析一餐时说明。</p>
          <div className="mt-4 grid gap-1">
            {addButton}
            <Link className={buttonVariants({ variant: 'ghost', className: 'text-primary' })} to={routePaths.analyze}>去分析一餐<ChevronRight aria-hidden="true" /></Link>
          </div>
        </div>
      ) : (
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-semibold">长期偏好 <span className="text-sm font-normal text-muted-foreground">{memories.length} 条</span></h2>
          {addButton}
        </div>
      )}
      {saved && <p role="status" className="rounded-xl bg-accent px-4 py-3 text-sm text-primary">已保存偏好</p>}
      {memories.length > 0 && (
        <div className="divide-y divide-border/60 overflow-hidden rounded-2xl border border-border/70 bg-card">
          {memories.map(memory => (
            <Link key={memory.id} to={`/app/me/memories/${memory.id}/edit`}
              className="flex items-center gap-3 p-4 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset active:bg-accent">
              <div className="min-w-0 flex-1 space-y-1.5">
                <p className="text-[15px] font-semibold leading-6 [overflow-wrap:anywhere]">
                  <span className="text-primary">{label[memory.category]}</span> · {memory.canonical_text}
                </p>
                <p className="text-[13px] leading-5 text-muted-foreground tabular-nums">{source[memory.source_kind]} · 更新于 {new Date(memory.updated_at).toLocaleString('zh-CN')}</p>
              </div>
              <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
            </Link>
          ))}
        </div>
      )}
      {!adding && <p className="px-1 text-[13px] leading-5 text-muted-foreground">明确写了“今天”或“本次”的临时要求不会自动保存到这里。</p>}
    </section>
  )
}
