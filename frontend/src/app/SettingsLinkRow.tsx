import { ChevronRight, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'

import { cn } from '@/components/ui/utils'

type SettingsLinkRowProps = {
  description: string
  icon: LucideIcon
  title: string
  to: string
  tile?: boolean
}

export function SettingsLinkRow({ description, icon: Icon, title, to, tile }: SettingsLinkRowProps) {
  return (
    <Link
      aria-label={title}
      aria-description={description}
      className={cn(
        'group grid min-w-0 items-center gap-x-3 text-foreground transition-colors hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset active:bg-accent motion-reduce:transition-none',
        tile
          ? 'grid-cols-[1fr_auto] gap-y-3 rounded-2xl border border-border/70 bg-card p-3 min-[375px]:p-4 [@media(max-height:680px)]:gap-y-2'
          : 'grid-cols-[auto_1fr_auto] border-b border-border/60 px-4 py-3 last:border-b-0 [@media(max-height:680px)]:py-2',
      )}
      to={to}
    >
      <span className={cn('grid size-10 shrink-0 place-items-center rounded-xl text-primary', tile ? 'bg-accent' : 'bg-muted')}>
        <Icon aria-hidden="true" className="size-5" strokeWidth={1.8} />
      </span>
      <span className={cn('min-w-0', tile && 'col-span-2 row-start-2')}>
        <span className="block text-[15px] font-semibold leading-6">{title}</span>
        <span className="mt-0.5 block text-[13px] leading-5 text-muted-foreground">{description}</span>
      </span>
      <ChevronRight aria-hidden="true" className="size-4 text-muted-foreground group-hover:text-primary motion-safe:transition-transform motion-safe:group-hover:translate-x-0.5" />
    </Link>
  )
}
