import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { FoodCorrectionForm } from './FoodCorrectionForm'

const foods = [
  { id: 'egg', name: '水煮 煮蛋', label: '水煮蛋', grams: '55' },
  { id: 'rice', name: 'cooked rice', label: '米饭', grams: '150' },
]

function setup(items = foods) {
  const onApply = vi.fn()
  const onCancel = vi.fn()
  render(<FoodCorrectionForm foods={items} onApply={onApply} onCancel={onCancel} disabled={false} error="" />)
  return { user: userEvent.setup(), onApply, onCancel, submit: screen.getByRole('button', { name: '应用修正' }) }
}

it('keeps old labels display-only until the user explicitly changes the preparation', async () => {
  const { user, onApply, onCancel, submit } = setup()
  const name = screen.getByLabelText('水煮蛋名称和做法')
  expect(name).toHaveValue('水煮蛋')
  await user.click(submit)
  expect(onCancel).toHaveBeenCalledOnce()
  expect(onApply).not.toHaveBeenCalled()
  await user.clear(name)
  await user.click(submit)
  expect(screen.getByRole('alert')).toHaveTextContent('请填写水煮蛋的名称和做法')
  expect(onApply).not.toHaveBeenCalled()
  await user.type(name, ' 煎蛋 ')
  const weight = screen.getByLabelText('米饭重量（克）')
  await user.clear(weight)
  await user.type(weight, '120')
  await user.click(submit)
  expect(onApply).toHaveBeenCalledWith({ egg: { name: '煎蛋' }, rice: { grams: '120' } })
})

it('sends name and weight for one item and ignores disabled edits on excluded items', async () => {
  const { user, onApply, submit } = setup()
  const name = screen.getByLabelText('米饭名称和做法')
  const weight = screen.getByLabelText('米饭重量（克）')
  await user.clear(name)
  await user.type(name, '熟鸡胸肉')
  await user.clear(weight)
  await user.type(weight, '0.1kg')
  await user.click(screen.getByRole('button', { name: '排除水煮蛋' }))
  expect(screen.getByLabelText('水煮蛋名称和做法')).toBeDisabled()
  await user.click(submit)
  expect(onApply).toHaveBeenCalledWith({ egg: { exclude: true }, rice: { name: '熟鸡胸肉', grams: '0.1kg' } })
})

it('never applies an ambiguous text adjustment to the first of two matching dishes', async () => {
  const { user, onApply, submit } = setup([...foods, { ...foods[0], id: 'other' }])
  await user.click(screen.getByRole('button', { name: '文字修正' }))
  await user.type(screen.getByLabelText('修正或排除项目'), '水煮蛋改为 100 克')
  await user.click(submit)
  expect(screen.getByRole('alert')).toHaveTextContent('匹配到多项食物')
  expect(onApply).not.toHaveBeenCalled()
})
