import { Dialog } from '@base-ui/react/dialog'
import { ArrowUpRight, Search, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { adminNavigation } from './adminNavigation'

const pages = adminNavigation.flatMap(group => group.items.map(item => ({ ...item, group: group.label })))

export function PageSearch() {
  const [open, setOpen] = useState(false)
  const [keyword, setKeyword] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const matches = pages.filter(item => [item.label, item.group, item.to].join(' ').toLowerCase().includes(keyword.trim().toLowerCase()))
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'k' || document.querySelector('[aria-modal=true]')) return
      event.preventDefault()
      setKeyword('')
      setOpen(true)
    }
    document.addEventListener('keydown', shortcut)
    return () => document.removeEventListener('keydown', shortcut)
  }, [])

  return <Dialog.Root open={open} onOpenChange={value => { setOpen(value); setKeyword('') }}>
    <Dialog.Trigger aria-label="查找页面" className="flex h-10 items-center gap-2 rounded-xl px-3 text-sm text-muted-foreground hover:bg-muted md:bg-background">
      <Search size={17} /><span className="hidden md:block">查找页面</span><kbd className="ml-5 hidden rounded-md border bg-white px-1.5 text-xs leading-5 md:block">⌘ / Ctrl K</kbd>
    </Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Backdrop className="fixed inset-0 z-50 bg-foreground/35 backdrop-blur-[2px]" />
      <Dialog.Popup initialFocus={input} className="admin-dialog fixed top-[10dvh] left-1/2 z-50 max-h-[80dvh] w-[calc(100%-32px)] max-w-lg -translate-x-1/2 bg-card p-3 shadow-xl">
        <Dialog.Title className="sr-only">查找页面</Dialog.Title>
        <div className="mb-2 flex items-center gap-3 border-b pb-3 pl-2">
          <Search size={19} className="text-primary" />
          <input ref={input} aria-label="页面名称" placeholder="输入页面名称" className="h-10 min-w-0 flex-1 px-1" value={keyword} onChange={e => setKeyword(e.target.value)}
            onKeyDown={event => {
              if (!event.nativeEvent.isComposing && event.key === 'Enter') event.currentTarget.closest('[role=dialog]')?.querySelector('a')?.click()
            }} />
          <Dialog.Close className="btn btn-quiet" aria-label="关闭查找"><X /></Dialog.Close>
        </div>
        {matches.map(({ label, icon: Icon, to }) => <Link className="flex items-center gap-3 rounded-xl p-3 text-sm hover:bg-muted focus-visible:bg-muted" key={to} to={to} onClick={() => { setOpen(false); setKeyword('') }}>
          <Icon size={18} className="text-primary" />{label}<ArrowUpRight className="ml-auto text-muted-foreground" size={16} />
        </Link>)}
        {!matches.length && <p className="p-6 text-center text-sm text-muted-foreground" role="status">没有匹配的页面</p>}
      </Dialog.Popup>
    </Dialog.Portal>
  </Dialog.Root>
}
