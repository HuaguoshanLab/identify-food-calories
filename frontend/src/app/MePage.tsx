import { BadgeCheck, MonitorSmartphone, SlidersHorizontal, Target, UserRound } from 'lucide-react'

import { useAuth } from '@/auth/useAuth'
import { Card } from '@/components/ui/card'
import { routePaths } from '@/routePaths'
import { SettingsLinkRow } from './SettingsLinkRow'

export function MePage() {
  const { user } = useAuth()
  return (
    <section className="space-y-5 pb-3 [@media(max-height:680px)]:space-y-4">
      {user && (
        <div className="flex items-center gap-3 rounded-2xl bg-primary px-4 py-5 text-primary-foreground min-[375px]:gap-4 [@media(max-height:680px)]:py-3">
          <span aria-hidden="true" className="grid size-12 shrink-0 place-items-center rounded-full bg-accent text-2xl font-bold text-primary uppercase min-[375px]:size-14">
            {user.email.slice(0, 1)}
          </span>
          <div className="min-w-0">
            <h2 className="text-lg font-semibold">我的账号</h2>
            <p className="mt-0.5 text-[13px] leading-5 text-primary-foreground/95 [overflow-wrap:anywhere] min-[375px]:text-sm">{user.email}</p>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
              <span className="rounded-full bg-primary-foreground/15 px-2 py-1">{user.role === 'admin' ? '管理员' : '普通用户'}</span>
              <span className="inline-flex items-center gap-1">
                {user.is_active && <BadgeCheck aria-hidden="true" className="size-4" />}
                {user.is_active ? '账号正常' : '账号停用'}
              </span>
            </div>
          </div>
        </div>
      )}
      <section aria-labelledby="diet-settings">
        <h2 id="diet-settings" className="mb-2 font-semibold">饮食与目标</h2>
        <div className="grid grid-cols-2 gap-3">
          <SettingsLinkRow tile description="身体数据与目标" icon={Target} title="个人资料" to={routePaths.profile} />
          <SettingsLinkRow tile description="忌口与口味" icon={SlidersHorizontal} title="饮食偏好与记忆" to="/app/me/memories" />
        </div>
      </section>
      <section aria-labelledby="account-settings">
        <h2 id="account-settings" className="mb-2 font-semibold">账号与安全</h2>
        <Card className="gap-0 py-0">
          <SettingsLinkRow description="邮箱、角色与账号状态" icon={UserRound} title="账号资料" to={routePaths.account} />
          <SettingsLinkRow description="管理登录设备或退出登录" icon={MonitorSmartphone} title="登录会话" to={routePaths.sessions} />
        </Card>
      </section>
    </section>
  )
}
