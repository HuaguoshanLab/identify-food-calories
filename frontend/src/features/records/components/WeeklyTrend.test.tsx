import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { WeeklyTrend } from './WeeklyTrend'

const week = Array.from({ length: 7 }, (_, index) => ({
  consumed_local_date: `2026-09-${String(1 + index).padStart(2, '0')}`,
  totals: { energy_kcal: String((index + 1) * 100), protein_g: '0', fat_g: '0', carbohydrate_g: '0' },
  meal_count: index,
}))

describe('WeeklyTrend', () => {
  it('为固定七日 SVG 提供图像语义、键盘点与相同数据表', () => {
    render(<WeeklyTrend week={week} />)

    expect(screen.getByRole('img', { name: '近七日能量趋势' })).toBeInTheDocument()
    expect(screen.getByRole('table', { name: '近七日能量数据表' })).toBeInTheDocument()
    const point = screen.getByRole('button', { name: /9月1日.*100 kcal/ })
    point.focus()
    fireEvent.keyDown(point, { key: 'ArrowRight' })
    expect(screen.getByRole('button', { name: /9月2日.*200 kcal/ })).toHaveFocus()
    expect(screen.getByText('9月2日 200 kcal · 1 餐')).toBeVisible()
    fireEvent.click(point)
    expect(screen.getByText('9月1日 100 kcal · 0 餐')).toBeVisible()
  })

  it('没有记录时提示如何开始，不把零值画成真实趋势', () => {
    render(<WeeklyTrend week={week.map(day => ({ ...day, meal_count: 0, totals: { ...day.totals, energy_kcal: '0' } }))} />)
    expect(screen.getByText(/近七日还没有记录/)).toBeVisible()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
  })

  it('区分漏记和将来的日期，曲线不会将缺失日当成零摄入', () => {
    const sparse = week.map((day, i) => i === 1 || i === 3 ? day : { ...day, meal_count: 0, totals: { ...day.totals, energy_kcal: '0' } })
    render(<WeeklyTrend today="2026-09-04" week={sparse} />)
    expect(screen.getByRole('img').querySelector('path')?.getAttribute('d')).not.toContain('L')
    fireEvent.click(screen.getByRole('button', { name: '9月3日 暂无记录' }))
    expect(screen.getByText('9月3日 · 暂无记录')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '9月5日 尚未到来' }))
    expect(screen.getByText('9月5日 · 尚未到来')).toBeVisible()
  })
})
