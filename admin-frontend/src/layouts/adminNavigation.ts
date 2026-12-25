import type { LucideIcon } from 'lucide-react'
import { ClipboardList, Gauge, History, Settings2, ShieldCheck, Users } from 'lucide-react'

export type AdminNavigationItem = Readonly<{
  icon: LucideIcon
  label: string
  to: string
}>

export type AdminNavigationGroup = Readonly<{
  id: string
  label?: string
  items: readonly AdminNavigationItem[]
}>

export const adminNavigation: readonly AdminNavigationGroup[] = [
  {
    id: 'workspace',
    items: [{ icon: Gauge, label: '运行概览', to: '/admin/overview' }],
  },
  {
    id: 'operations',
    label: '系统运行',
    items: [
      { icon: ClipboardList, label: '运行审计', to: '/admin/runs' },
      { icon: Settings2, label: '模型服务', to: '/admin/model-configs' },
      { icon: History, label: '操作审计', to: '/admin/audit' },
    ],
  },
  {
    id: 'system-management',
    label: '系统管理',
    items: [
      { icon: Users, label: '管理员管理', to: '/admin/users' },
      { icon: ShieldCheck, label: '角色管理', to: '/admin/roles' },
    ],
  },
] as const

const allNavigationItems = adminNavigation.flatMap((group) => group.items)

export function adminRouteMeta(pathname: string) {
  const item = allNavigationItems.find(({ to }) => pathname === to)
  const group = adminNavigation.find(({ items }) => items.some(({ to }) => to === item?.to))

  return {
    breadcrumbs: [...(group?.label ? [group.label] : []), item?.label ?? '管理后台'],
    label: item?.label ?? '管理后台',
  }
}
