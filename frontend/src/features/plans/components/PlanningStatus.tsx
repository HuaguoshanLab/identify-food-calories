import { CircleAlert, CircleCheck } from 'lucide-react'
import { useEffect, useRef } from 'react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'

export function FocusedPlanningAlert({ children, title }: { children: React.ReactNode; title: string }) {
  const alertRef = useRef<HTMLDivElement>(null)
  useEffect(() => { alertRef.current?.focus() }, [])
  return <Alert ref={alertRef} role="alert" tabIndex={-1} variant="destructive"><CircleAlert aria-hidden="true" /><AlertTitle>{title}</AlertTitle><AlertDescription>{children}</AlertDescription></Alert>
}

export function CompletedPlanningStatus() {
  return <p aria-live="polite" className="flex items-center gap-2 text-sm text-muted-foreground"><CircleCheck aria-hidden="true" className="size-4" />计划已生成。</p>
}
