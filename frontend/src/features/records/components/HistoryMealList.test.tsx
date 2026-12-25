import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { HistoryMealList } from './HistoryMealList'
import type { DashboardHistoryPage } from '../api/dashboard'

const page: DashboardHistoryPage = {
  groups: [{
    consumed_local_date: '2026-09-01',
    totals: { energy_kcal: '500', protein_g: '20', fat_g: '10', carbohydrate_g: '65' },
    meal_count: 1,
    items: [{ meal_slot: 'breakfast', id: '2f08b92e-4a88-4af3-ae0f-cc9f9251f201', consumed_at: '2026-09-01T12:00:00Z', totals: { energy_kcal: '500', protein_g: '20', fat_g: '10', carbohydrate_g: '65' } }],
  }],
  next_cursor: 'opaque-next-cursor',
}

describe('HistoryMealList', () => {
  it('按服务端 local-date 分组并只将 opaque cursor 交给加载更多回调', () => {
    const loadMore = vi.fn()
    render(<MemoryRouter><HistoryMealList isLoadingMore={false} onLoadMore={loadMore} page={page} /></MemoryRouter>)

    expect(screen.getByRole('heading', { name: '历史记录' })).toBeInTheDocument()
    expect(screen.getByText('早餐')).toBeInTheDocument()
    expect(screen.getByText('2026年9月1日')).toBeInTheDocument()
    screen.getByRole('button', { name: '加载更多记录' }).click()
    expect(loadMore).toHaveBeenCalledWith('opaque-next-cursor')
  })

  it('没有历史时呈现真实空态', () => {
    render(<MemoryRouter><HistoryMealList isLoadingMore={false} onLoadMore={vi.fn()} page={{ groups: [], next_cursor: null }} /></MemoryRouter>)
    expect(screen.getByText('还没有已保存的餐食')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '去分析一餐' })).toHaveAttribute('href', '/app/analyze')
  })

  it('分页失败保留已加载的餐食，下一页续接同一天时合并日期和小计', () => {
    const first = page.groups[0]
    const second = { ...first, items: [{ ...first.items[0], id: 'second', food_names: ['水煮蛋', '牛奶'] }] }
    const onLoadMore = vi.fn()
    const props = { isLoadingMore: false, today: first.consumed_local_date, onLoadMore }
    const { rerender } = render(<MemoryRouter><HistoryMealList {...props} loadFailed page={page} /></MemoryRouter>)
    expect(screen.getByText('已加载 1 餐')).toBeVisible()
    expect(screen.getByRole('link', { name: /早餐/ })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '重新加载更多记录' }))
    expect(onLoadMore).toHaveBeenCalledWith(page.next_cursor)
    rerender(<MemoryRouter><HistoryMealList {...props} page={{ groups: [first, second], next_cursor: null }} /></MemoryRouter>)
    expect(screen.getByText('今天')).toBeVisible()
    expect(screen.getByText('2 餐 · 1,000 kcal')).toBeVisible()
    expect(screen.getByRole('link', { name: /水煮蛋、牛奶/ })).toHaveAttribute('href', '/app/records/second')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('先展示最近两天，展开更早的日期无需重新请求', () => {
    const groups = ['03', '02', '01'].map(day => ({ ...page.groups[0], consumed_local_date: '2026-09-' + day }))
    const onLoadMore = vi.fn()
    render(<MemoryRouter><HistoryMealList page={{ groups, next_cursor: null }} onLoadMore={onLoadMore} isLoadingMore={false} /></MemoryRouter>)
    expect(screen.queryByText('2026年9月1日')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '查看更早记录' }))
    expect(screen.getByText('2026年9月1日')).toBeVisible()
    expect(onLoadMore).not.toHaveBeenCalled()
  })
})
