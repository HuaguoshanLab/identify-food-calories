import { Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { useAuth } from '@/auth/useAuth'
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { deleteMemory, getMemory, updateMemory } from '../api/client'

export function MemoryEditPage() {
  const { memoryId = '' } = useParams()
  return <MemoryEditor key={memoryId} memoryId={memoryId} />
}

function MemoryEditor({ memoryId }: { memoryId: string }) {
  const navigate = useNavigate()
  const { request } = useAuth()
  const [value, setValue] = useState<string>()
  const [open, setOpen] = useState(false)
  const [pending, setPending] = useState<'save' | 'delete'>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    void getMemory(request, memoryId).then(memory => {
      if (active) setValue(memory.canonical_text)
    }).catch(() => { if (active) setError('无法加载这条记忆。') })
    return () => { active = false }
  }, [memoryId, request, attempt])

  async function submit(action: 'save' | 'delete') {
    if (pending || value === undefined) return
    setPending(action)
    setError('')
    try {
      if (action === 'save') await updateMemory(request, memoryId, value)
      else await deleteMemory(request, memoryId)
      navigate('/app/me/memories', { replace: true })
    } catch {
      setError(action === 'save' ? '保存失败，请重试。' : '删除失败，请重试。')
      setOpen(false)
      setPending(undefined)
    }
  }

  if (value === undefined) return error ? (
    <div className="space-y-3">
      <p className="text-sm text-destructive" role="alert">{error}</p>
      <Button variant="outline" onClick={() => { setError(''); setAttempt(count => count + 1) }}>重新尝试</Button>
    </div>
  ) : <p role="status" className="text-sm text-muted-foreground">正在读取偏好…</p>

  return (
    <section className="space-y-4">
      <div className="space-y-3 rounded-2xl border border-border/70 bg-card p-4">
        <Label htmlFor="memory-text">偏好内容</Label>
        <textarea rows={4} id="memory-text" className="block w-full resize-y rounded-xl border border-input p-3 text-base leading-6 focus-visible:ring-2 focus-visible:ring-ring"
          disabled={!!pending} onChange={event => setValue(event.target.value)} value={value} aria-describedby="memory-hint" />
        <p id="memory-hint" className="text-[13px] leading-5 text-muted-foreground">保存后来源会显示为“用户手动维护”。</p>
      </div>
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      <Button className="w-full" disabled={!value.trim() || !!pending} onClick={() => void submit('save')}>
        {pending === 'save' ? '正在保存…' : '保存修改'}
      </Button>
      <Button className="w-full text-destructive hover:bg-destructive/10 hover:text-destructive" disabled={!!pending} onClick={() => setOpen(true)} variant="ghost">
        <Trash2 aria-hidden="true" />删除这条记忆
      </Button>
      <AlertDialog onOpenChange={setOpen} open={open}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>删除这条记忆？</AlertDialogTitle>
            <AlertDialogDescription>删除后，后续建议不会再参考它。此操作无法撤销。</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={!!pending}>取消</AlertDialogCancel>
            <AlertDialogAction disabled={!!pending} onClick={() => void submit('delete')} variant="destructive">确认删除</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  )
}
