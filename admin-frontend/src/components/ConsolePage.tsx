import { Inbox, RefreshCw } from 'lucide-react'
import { useRef, type ReactNode } from 'react'
import { useOutletContext } from 'react-router-dom'

export function ConsolePage({ id, title, description, actions, children }: {
  id: string; title: string; description: ReactNode; actions?: ReactNode; children: ReactNode
}) {
  const insideShell = useOutletContext() === 'admin-shell'
  const ref = useRef<HTMLElement>(null)
  const content = <>
    <header className="page-title">
      <div><h1 id={id + '-title'}>{title}</h1><p>{description}</p></div>
      {actions}
    </header>
    {children}
  </>
  if (insideShell) return <section className="admin-page" aria-labelledby={id + '-title'}>{content}</section>
  return <>
    <a className="sr-only focus:not-sr-only" href={'#' + id} onClick={() => ref.current?.focus()}>跳到主要内容</a>
    <main id={id} className="admin-page" ref={ref} tabIndex={-1}>{content}</main>
  </>
}

export function Refresh({ busy, onClick }: { busy: boolean; onClick: () => void }) {
  return <button type="button" className="btn" onClick={onClick} disabled={busy}>
    <RefreshCw aria-hidden="true" className={busy ? 'motion-safe:animate-spin' : ''} />{busy ? '刷新中' : '刷新'}
  </button>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="flex flex-col items-center gap-3 px-5 py-10 text-center text-sm text-muted-foreground">
    <span className="icon-box"><Inbox aria-hidden="true" /></span>{children}
  </div>
}

export function LoadError({ children, retry }: { children: ReactNode; retry: () => void }) {
  return <div className="admin-error" role="alert">{children}<button type="button" className="btn" onClick={retry}>重试</button></div>
}

export function utcTime(value: string) {
  return new Date(value).toISOString().slice(0, 19).replace('T', ' ')
}
