import { useEffect, useRef, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { MealIllustration } from '@/components/MealIllustration'
import { buttonVariants } from '@/components/ui/button'

type PublicPageProps = {
  children?: ReactNode
  description: string
  progress?: string
  title: string
}

function PublicPage({ children, description, progress, title }: PublicPageProps) {
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    headingRef.current?.focus()
  }, [])

  return (
    <section className="mx-auto flex w-full max-w-md flex-col pt-[clamp(12px,5dvh,56px)]">
      <div className="min-w-0 px-1 min-[375px]:px-2">
        {progress ? <p className="mb-2 text-sm text-muted-foreground">{progress}</p> : null}
        <h1 ref={headingRef} tabIndex={-1} className="shell-heading text-[28px] leading-10 font-bold tracking-tight">
          {title}
        </h1>
        <p className="mt-1.5 text-sm leading-6 text-muted-foreground">{description}</p>
        {children}
      </div>
    </section>
  )
}

export function LandingPage() {
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    headingRef.current?.focus()
  }, [])

  return (
    <div className="mx-auto flex w-full max-w-md flex-col items-center gap-7 py-4 text-center">
      <section className="w-full">
        <div className="relative mb-7 grid place-items-center overflow-hidden rounded-[28px] bg-accent/75">
          <MealIllustration className="w-full max-w-[340px] py-3" />
        </div>
        <h1 ref={headingRef} tabIndex={-1} className="shell-heading text-[24px] font-bold leading-[1.4] tracking-tight min-[375px]:text-[27px]">
          好好吃饭，轻松记录
        </h1>
        <p className="mt-3 text-sm leading-6 text-muted-foreground text-balance">
          拍照或写下吃了什么，查看热量和营养估算。
        </p>
      </section>
      <div className="flex w-full flex-col gap-3">
        <Link className={buttonVariants({ className: 'h-12 w-full text-base font-semibold' })} to="/register">
          创建账号
        </Link>
        <Link className={buttonVariants({ className: 'h-12 w-full text-base font-semibold text-primary', variant: 'outline' })} to="/login">
          登录
        </Link>
      </div>
      <nav aria-label="法律信息" className="flex items-center justify-center gap-4 text-[13px] text-muted-foreground">
        <Link className="inline-flex min-h-11 items-center hover:text-primary" to="/privacy">查看隐私说明</Link>
        <span className="h-3 w-px bg-border" aria-hidden="true" />
        <Link className="inline-flex min-h-11 items-center hover:text-primary" to="/terms">查看使用条款</Link>
      </nav>
    </div>
  )
}

type AuthEntryPageProps = {
  children?: ReactNode
  description: string
  progress?: string
  title: string
}

export function AuthEntryPage({ children, description, progress, title }: AuthEntryPageProps) {
  return (
    <PublicPage description={description} progress={progress} title={title}>
      {children}
    </PublicPage>
  )
}

export function PrivacyPage() {
  return (
    <LegalPage
      title="隐私说明"
      description="我们只在提供账号与饮食服务所必需的范围内处理信息。认证安全状态由服务器验证。"
    />
  )
}

export function TermsPage() {
  return (
    <LegalPage
      title="使用条款"
      description="饮食分析和规划结果仅作普通饮食参考，不提供医疗诊断或治疗建议。"
    />
  )
}

function LegalPage({ description, title }: Omit<PublicPageProps, 'children'>) {
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    headingRef.current?.focus()
  }, [])

  return (
    <article className="mx-auto flex w-full max-w-md flex-col gap-6 py-8">
      <div className="flex flex-col gap-4">
        <h1 ref={headingRef} tabIndex={-1} className="text-[28px] leading-9 font-semibold tracking-tight">
          {title}
        </h1>
        <p className="text-base leading-6 text-muted-foreground">{description}</p>
      </div>
      <Link className="w-fit text-sm text-foreground underline underline-offset-4 hover:text-primary" to="/">
        返回首页
      </Link>
    </article>
  )
}
