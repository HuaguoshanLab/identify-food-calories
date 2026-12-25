import { useEffect, useRef, useState } from 'react'

type Page<T> = { items: T[]; next_cursor: string | null }
type Options<F, T, M> = {
  accessToken?: string
  initial: F
  read: (token: string, filters: F, cursor?: string) => Promise<Page<T>>
  summarize?: (token: string, filters: F) => Promise<M>
  onSessionExpired: () => void
}

// A new filter or refresh invalidates outstanding cursor reads as well as the first page.
export function useReport<F, T, M = never>({ accessToken, initial, read, summarize, onSessionExpired }: Options<F, T, M>) {
  const [filters, setFilters] = useState(initial)
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<{ data: Page<T>; summary?: M; page: number }>()
  const [paging, setPaging] = useState(false)
  const [error, setError] = useState('')
  const [denied, setDenied] = useState(false)
  const cursors = useRef<(string | undefined)[]>([])
  const generation = useRef(0)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!accessToken) return
    const id = ++generation.current
    setResult(undefined)
    setPaging(false)
    setError('')
    cursors.current = [undefined]
    void Promise.all([read(accessToken, filters), summarize?.(accessToken, filters)]).then(([data, summary]) => {
      if (generation.current === id) setResult({ data, summary, page: 1 })
    }).catch(reason => {
      if (generation.current !== id) return
      if (reason.status === 401 || reason.status === 403) {
        setDenied(true)
        onSessionExpired()
      } else setError('读取失败，请重试或调整筛选条件。')
    })
    return () => { generation.current++ }
  }, [accessToken, filters, revision, read, summarize, onSessionExpired])

  async function go(page: number) {
    if (!result || paging || !accessToken || page < 1) return
    const id = generation.current
    const cursor = page > result.page ? result.data.next_cursor ?? undefined : cursors.current[page - 1]
    if (page !== 1 && !cursor) return
    setPaging(true)
    setError('')
    try {
      const data = await read(accessToken, filters, cursor)
      if (generation.current !== id) return
      cursors.current[page - 1] = cursor
      setResult({ ...result, data, page })
      if (ref.current) ref.current.scrollTop = 0
    } catch (reason) {
      if (generation.current !== id) return
      if (reason instanceof Error && 'status' in reason && (reason.status === 401 || reason.status === 403)) {
        setResult(undefined)
        setDenied(true)
        onSessionExpired()
      } else setError('翻页失败，当前页已保留。')
    } finally {
      if (generation.current === id) setPaging(false)
    }
  }

  function change(patch: Partial<F>) {
    setFilters(current => ({ ...current, ...patch }))
  }
  return {
    filters, change, reset: setFilters, refresh: () => setRevision(n => n + 1), go, result,
    ref, paging, error, denied: denied || !accessToken, loading: !result && !error,
  }
}
