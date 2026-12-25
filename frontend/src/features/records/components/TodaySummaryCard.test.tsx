import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { TodaySummaryCard } from './TodaySummaryCard'
import { dashboardTargetEligibilitySchema, type DashboardOverview } from '../api/dashboard'

const eligibleOverview: { today: DashboardOverview['today']; target_eligibility: NonNullable<DashboardOverview['target_eligibility']> } = {
  today: {
    consumed_local_date: '2026-09-02',
    totals: { energy_kcal: '612.000', protein_g: '31.5', fat_g: '18', carbohydrate_g: '72' },
    meal_count: 2,
  },
  target_eligibility: {
    eligible: true,
    target_version: 'target-v1',
    target: { energy_kcal: { lower: '500', upper: '700' }, protein_g: { lower: '25', upper: '40' }, fat_g: { lower: '10', upper: '25' }, carbohydrate_g: { lower: '60', upper: '90' } },
  },
}

describe('TodaySummaryCard', () => {
  it('将资格 DTO 的额外字段视为不可信响应', () => {
    expect(dashboardTargetEligibilitySchema.safeParse({ eligible: false, guessed_target: 'nope' }).success).toBe(false)
  })

  it('在同一首屏卡片按既定层级展示 overview 的事实总量和餐数', () => {
    render(<TodaySummaryCard overview={eligibleOverview} />)

    expect(screen.getByText('今日已记录摄入')).toBeInTheDocument()
    expect(screen.getByText('612').closest('p')).toHaveClass('tabular-nums')
    expect(screen.getByText('2 餐')).toHaveClass('tabular-nums')
    expect(screen.getByText('蛋白质')).toBeInTheDocument()
    expect(screen.getByText('每日目标 500–700 kcal')).toBeVisible()
    expect(screen.getByLabelText('蛋白质目标状态：适中')).toBeVisible()
    expect(screen.queryByText('612.0 kcal')).not.toBeInTheDocument()
  })

  it('未记录餐食时不把空数据当作营养摄入偏低', () => {
    const today = { ...eligibleOverview.today, meal_count: 0, totals: { energy_kcal: '0', protein_g: '0', fat_g: '0', carbohydrate_g: '0' } }
    render(<TodaySummaryCard overview={{ ...eligibleOverview, today }} />)
    expect(screen.getByText('0 餐')).toBeVisible()
    expect(screen.queryByText('偏低')).not.toBeInTheDocument()
  })

  it.each([
    { ...eligibleOverview, target_eligibility: { eligible: false as const } },
    { ...eligibleOverview, target_eligibility: undefined },
  ])('资格缺失或为 false 时保留事实且不虚构目标', (overview) => {
    render(<TodaySummaryCard overview={overview} />)

    expect(screen.getByText('612').closest('p')).toBeInTheDocument()
    expect(screen.getByText('2 餐')).toBeInTheDocument()
    expect(screen.getByText('蛋白质')).toBeInTheDocument()
    expect(screen.getByText('31.5')).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: '宏量营养素相对目标状态' })).not.toBeInTheDocument()
    expect(screen.queryByText(/%/)).not.toBeInTheDocument()
    expect(screen.getByText('尚未获得可用的营养目标')).toBeInTheDocument()
  })
})
