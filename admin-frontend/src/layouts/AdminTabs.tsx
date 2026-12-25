import { X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { adminRouteMeta } from './adminNavigation'

const overview = '/admin/overview'
type Tab = { path: string; search: string }
const home = { path: overview, search: '' }

export function AdminTabs() {
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  const strip = useRef<HTMLDivElement>(null)
  const [tabs, setTabs] = useState<Tab[]>([home])

  useEffect(() => {
    // A different audit interval updates its existing tab, without opening duplicates.
    setTabs(current => current.some(tab => tab.path === pathname)
      ? current.map(tab => tab.path === pathname ? { path: pathname, search } : tab)
      : [...current, { path: pathname, search }])
  }, [pathname, search])

  useEffect(() => {
    const container = strip.current
    const selected = container?.querySelector<HTMLElement>('[aria-selected="true"]')?.parentElement
    if (!container || !selected) return
    const offset = selected.offsetLeft - container.scrollLeft
    if (offset < 0) container.scrollLeft += offset
    else if (offset + selected.offsetWidth > container.clientWidth) container.scrollLeft += offset + selected.offsetWidth - container.clientWidth
  }, [tabs, pathname])

  function closeTab(path: string) {
    const index = tabs.findIndex(tab => tab.path === path)
    const remaining = tabs.filter(tab => tab.path !== path)
    setTabs(remaining)
    if (path === pathname) {
      const fallback = remaining[index - 1] ?? home
      void navigate(fallback.path + fallback.search)
    }
  }

  return <div aria-label="已打开页面" ref={strip} className="relative flex h-11 items-end gap-2 overflow-x-auto border-b bg-white px-4 sm:px-6" role="tablist">
    {tabs.map(({ path, search: query }) => {
      const active = path === pathname
      const { label } = adminRouteMeta(path)
      return <div className={`flex h-10 shrink-0 items-center border-b-2 px-1 text-sm ${active ? 'border-primary font-semibold text-primary' : 'border-transparent text-muted-foreground hover:text-primary'}`} key={path}>
        <Link role="tab" aria-selected={active} className="flex h-full items-center px-2" to={path + query}
          onKeyDown={e => {
            if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
            e.preventDefault()
            const links = Array.from(strip.current!.querySelectorAll<HTMLAnchorElement>('[role=tab]'))
            const next = links[(links.indexOf(e.currentTarget) + (e.key === 'ArrowRight' ? 1 : -1) + links.length) % links.length]
            next.focus()
            next.click()
          }}>{label}</Link>
        {path !== overview && <button aria-label={`关闭${label}`} className="grid size-7 place-items-center rounded-md hover:bg-muted" onClick={() => closeTab(path)} type="button"><X aria-hidden="true" size={14} /></button>}
      </div>
    })}
  </div>
}
