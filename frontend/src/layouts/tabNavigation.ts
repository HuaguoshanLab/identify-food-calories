import { routePaths } from '@/routePaths'

/** 四个实心图标共用 24 × 24 画布，内孔镂空以透出选中底色。 */
export const tabNavigation = [
  {
    label: '分析', title: '分析这餐', to: routePaths.analyze,
    iconPath: 'M12 0a12 12 0 1 0 0 24 12 12 0 0 0 0-24Zm0 5.5a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13Z',
  },
  {
    label: '记录', title: '饮食记录', to: routePaths.records,
    iconPath: 'M7 1.5h10A4 4 0 0 1 21 5.5v13a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4v-13a4 4 0 0 1 4-4ZM8 7a1 1 0 0 0 0 2h8a1 1 0 0 0 0-2ZM8 12a1 1 0 0 0 0 2h5a1 1 0 0 0 0-2Z',
  },
  {
    label: '计划', title: '饮食计划', to: routePaths.plans,
    iconPath: 'M6 3V2a1.25 1.25 0 0 1 2.5 0v1h7V2A1.25 1.25 0 0 1 18 2v1a4 4 0 0 1 4 4v11a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4V7a4 4 0 0 1 4-4Zm10.9 9.1a1.15 1.15 0 0 0-1.6-1.6l-4.5 4.4-2.1-2.1a1.15 1.15 0 0 0-1.6 1.6l2.9 3a1.15 1.15 0 0 0 1.6 0Z',
  },
  {
    label: '我的', title: '我的', to: routePaths.me,
    iconPath: 'M12 1.5a5 5 0 1 0 0 10 5 5 0 0 0 0-10ZM12 13.5c-6.65 0-11 2.9-11 7.1 0 1.2.75 1.9 2 1.9h18c1.25 0 2-.7 2-1.9 0-4.2-4.35-7.1-11-7.1Z',
  },
] as const
