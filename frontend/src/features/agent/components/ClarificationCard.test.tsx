import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ClarificationCard, type ClarificationQuestion } from './ClarificationCard'

const optional: ClarificationQuestion = {
  item_id: 'food', field: 'grams', message: '请核对份量', can_accept_estimate: true, candidates: [],
}
const required: ClarificationQuestion = {
  item_id: 'other', field: 'preparation', message: '请补充名称和做法', can_set_grams: true, candidates: [],
}

function props(questions: ClarificationQuestion[]) {
  return {
    questions,
    understood: [{ item_id: 'food', name: '核桃仁', grams: '48', is_estimated: true }],
    items: [{ item_id: 'food', grams: '48', energy_kcal: '316.8' }],
    displayName: (s: string) => s,
    disabled: false,
    error: '',
    onSubmit: vi.fn(),
  }
}

describe('ClarificationCard', () => {
  it('never preselects a suggested weight and collects the required identity separately', async () => {
    const user = userEvent.setup()
    const view = props([optional, required])
    render(<ClarificationCard {...view} />)
    expect(screen.getByText('核桃仁 · 约 48g')).toBeInTheDocument()
    const keep = screen.getByRole('button', { name: '保留估算 48 克 · 316.8 千卡' })
    const send = screen.getByRole('button', { name: '提交补充信息' })
    expect(keep).toHaveAttribute('aria-pressed', 'false')
    await user.click(send)
    expect(view.onSubmit).not.toHaveBeenCalled()
    expect(screen.getAllByRole('alert')).toHaveLength(2)
    await user.click(keep)
    await user.type(screen.getByLabelText('可同时填写实际重量（选填）'), '80g')
    await user.click(send)
    expect(view.onSubmit).not.toHaveBeenCalled()
    await user.type(screen.getByLabelText('明确做法的食物名称'), '清蒸鱼')
    await user.click(send)
    expect(view.onSubmit).toHaveBeenCalledWith({
      food: { accept_estimate: true }, other: { name: '清蒸鱼', grams: '80g' },
    })
  })

  it('typed corrections supersede acceptance and are retained after a rejected submission', async () => {
    const user = userEvent.setup()
    const view = props([optional])
    const { rerender } = render(<ClarificationCard {...view} />)
    const keep = screen.getByRole('button', { name: /保留估算/ })
    await user.click(keep)
    expect(keep).toHaveAttribute('aria-pressed', 'true')
    const input = screen.getByLabelText('或填写实际份量')
    await user.type(input, '10kg')
    expect(keep).toHaveAttribute('aria-pressed', 'false')
    await user.keyboard('{Enter}')
    expect(view.onSubmit).toHaveBeenCalledWith({ food: { grams: '10kg' } })
    rerender(<ClarificationCard {...view} error="超过重量上限" />)
    expect(input).toHaveValue('10kg')
    expect(screen.getByRole('alert')).toHaveTextContent('超过重量上限')
    await user.click(keep)
    expect(input).toHaveValue('')
    await user.click(screen.getByRole('button', { name: '提交补充信息' }))
    expect(view.onSubmit).toHaveBeenLastCalledWith({ food: { accept_estimate: true } })
  })

  it('allows a weight-only adjustment of a suggested recipe without guessing a name', async () => {
    const user = userEvent.setup()
    const view = props([{ ...required, item_id: 'food', can_accept_estimate: true }])
    render(<ClarificationCard {...view} />)
    await user.type(screen.getByLabelText('可同时填写实际重量（选填）'), '0.1kg')
    await user.click(screen.getByRole('button', { name: '提交补充信息' }))
    expect(view.onSubmit).toHaveBeenCalledWith({ food: { grams: '0.1kg' } })
  })
})
