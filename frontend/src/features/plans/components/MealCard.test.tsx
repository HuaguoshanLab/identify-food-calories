import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { planReportSchema } from '../api/report'
import { MealCard } from './MealCard'

const nutrients = { energy_kcal: '180', protein_g: '10', fat_g: '4', carbohydrate_g: '25' }
const meal = { slot: 'lunch', display_name: '午餐组合餐', portion_grams: '450', portion_description: '三种食物', method_tags: ['蒸'], flavour_tags: ['清淡'], matched_preference_summaries: [], matched_exclusion_summaries: [], nutrients: { ...nutrients, energy_kcal: '540' } }
const items = [
  { meal_role: 'staple', display_name: '米饭' }, { meal_role: 'protein', display_name: '鸡胸肉' }, { meal_role: 'vegetable', display_name: '西兰花' },
].map(item => ({ ...item, portion_grams: '150', portion_description: '一份', method_tags: ['蒸'], flavour_tags: ['清淡'], nutrients }))
function report(mealItems?: unknown[]) {
  return { stage: 'complete', disclaimer: '普通饮食参考，不替代医疗建议。', target: Object.fromEntries(Object.keys(nutrients).map(key => [key, { lower: '0', upper: '2000' }])), meals: [{ ...meal, slot: 'breakfast' }, { ...meal, ...(mealItems ? { items: mealItems } : {}) }, { ...meal, slot: 'dinner' }] }
}

describe('MealCard components', () => {
  it('整餐的热量、份量和记餐按钮集中展示，不挂在组合餐的最后一道菜下', () => {
    const data = planReportSchema.parse(report(items))
    render(<MealCard meal={data.meals[1]} recordAction={<button>午餐，我吃了</button>} />)
    const summary = within(screen.getByRole('group', { name: '午餐合计' }))
    expect(summary.getByText('合计 540 kcal')).toBeVisible()
    expect(summary.getByText('450g · 三种食物')).toBeVisible()
    expect(summary.getByRole('button', { name: '午餐，我吃了' })).toBeVisible()
    expect(summary.queryByText('西兰花')).not.toBeInTheDocument()
    expect(screen.getAllByRole('button')).toHaveLength(1)
  })

  it.each([
    ['全麦馒头配豆浆、炒蛋与凉拌菠菜', ['全麦馒头', '豆浆', '炒蛋', '凉拌菠菜']],
    ['番茄鲈鱼配杂粮饭与清炒芥蓝', ['番茄鲈鱼', '杂粮饭', '清炒芥蓝']],
    ['香菇豆腐炖红薯粉配白灼生菜', ['香菇豆腐炖红薯粉', '白灼生菜']],
    ['配方奶搭配面包（燕麦、坚果）与水果', ['配方奶', '面包（燕麦、坚果）', '水果']],
  ] as const)('将组合名称“%s”按原顺序分成独立菜品，仅展示整餐份量与热量', (name, expected) => {
    const lunch = planReportSchema.parse(report()).meals[1]
    render(<MealCard meal={{ ...lunch, display_name: name }} />)
    const dishes = within(screen.getByRole('list', { name: '午餐菜品' })).getAllByRole('listitem')
    expect(dishes.map(dish => dish.textContent)).toEqual(expected)
    for (const dish of dishes) expect(dish.querySelector('svg[aria-hidden="true"] use')).not.toBeNull()
    expect(screen.queryByText(name)).not.toBeInTheDocument()
    expect(screen.getByText('合计 540 kcal')).toBeVisible()
    expect(screen.getByText('450g · 三种食物')).toBeVisible()
  })

  it('早餐逐道匹配插画，未知菜品使用中性餐盖', () => {
    const breakfast = planReportSchema.parse(report()).meals[0]
    render(<MealCard meal={{ ...breakfast, display_name: '全麦馒头配豆浆、炒蛋与凉拌菠菜、今日特选' }} />)
    const rows = within(screen.getByRole('list', { name: '早餐菜品' })).getAllByRole('listitem')
    expect(rows.map(row => row.querySelector('use')?.getAttribute('href')?.split('#').pop()))
      .toEqual(['buns', 'milk', 'scramble', 'spinach', 'covered-dish'])
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
  })

  it('保留单道菜名，做法和口味按需展开并去重，没有标签时不留入口', async () => {
    const user = userEvent.setup()
    const lunch = planReportSchema.parse(report()).meals[1]
    const name = '番茄鲈鱼'
    const { rerender } = render(<MealCard meal={{ ...lunch, display_name: name, method_tags: ['清蒸、焖烧', '清蒸、焖烧'], flavour_tags: ['清淡', '清淡'] }} />)
    expect(screen.getByText(name)).toBeVisible()
    const toggle = screen.getByText('做法与口味')
    expect(screen.getByText('清蒸、焖烧')).not.toBeVisible()
    await user.click(toggle)
    const tags = within(screen.getByLabelText('烹饪与口味标签'))
    expect(tags.getByText('清蒸、焖烧')).toBeVisible()
    expect(tags.getByText('清淡')).toBeVisible()
    await user.click(toggle)
    expect(tags.getByText('清淡')).not.toBeVisible()
    rerender(<MealCard meal={{ ...lunch, method_tags: [], flavour_tags: [] }} />)
    expect(screen.queryByLabelText('烹饪与口味标签')).not.toBeInTheDocument()
    expect(screen.queryByText('做法与口味')).not.toBeInTheDocument()
    expect(screen.getByText('合计 540 kcal')).toBeVisible()
  })

  it('逐项展示菜名、角色、克数和热量，同时只显示一次餐次总热量', () => {
    const data = planReportSchema.parse(report(items))
    render(<MealCard meal={data.meals[1]} />)
    for (const label of ['米饭', '鸡胸肉', '西兰花', '主食', '蛋白质菜', '蔬菜']) expect(screen.getByText(label)).toBeVisible()
    expect(screen.getAllByText('150g · 一份')).toHaveLength(3)
    expect(screen.getAllByText('180 kcal')).toHaveLength(3)
    expect(screen.getByText('合计 540 kcal')).toBeVisible()
  })
  it('份量说明仅重复克数时只展示一次重量', () => {
    const data = planReportSchema.parse(report())
    render(<MealCard meal={{ ...data.meals[1], portion_description: '450 克' }} />)
    expect(screen.getByText('450g')).toBeVisible()
    expect(screen.queryByText(/450 克/)).not.toBeInTheDocument()
  })

  it('兼容没有明细的旧报告，拒绝残缺组合和泄露内部身份的报告', () => {
    const data = planReportSchema.parse(report())
    render(<MealCard meal={data.meals[1]} />)
    expect(screen.getByText('午餐组合餐')).toBeVisible()
    expect(screen.getByText('450g · 三种食物')).toBeVisible()
    expect(planReportSchema.safeParse(report(items.slice(0, 2))).success).toBe(false)
    expect(planReportSchema.safeParse(report([{ ...items[0], recipe_id: 'internal' }, ...items.slice(1)])).success).toBe(false)
  })
})
