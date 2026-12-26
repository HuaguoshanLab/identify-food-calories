import type { PlanMeal } from '../api/report'
import { slotLabels, splitMealName } from '../format'
import artwork from './dish-art.svg?no-inline'

// 只为菜单选择装饰插画。餐单没提供的食材、份量和营养信息不能从插画推断。
const illustrations: [RegExp, string][] = [
  [/馒头/, 'buns'],
  [/豆浆|牛奶|燕麦奶/, 'milk'],
  [/面包|吐司/, 'bread'],
  [/炒蛋|炒鸡蛋/, 'scramble'],
  [/水煮蛋|白煮蛋|煮鸡蛋|溏心蛋/, 'egg'],
  [/粥|燕麦糊/, 'porridge'],
  [/杂粮饭|糙米饭|五谷饭|紫米饭|藜麦饭/, 'grain-rice'],
  [/^(?:白|蒸|香)?米饭$/, 'rice'],
  [/香菇.*豆腐|豆腐.*香菇/, 'mushroom-tofu'],
  [/豆腐/, 'tofu'],
  [/番茄.*鱼|西红柿.*鱼/, 'tomato-fish'],
  [/鲈鱼|鲫鱼|鲳鱼|鳜鱼|黄鱼|鲤鱼|清蒸鱼/, 'fish'],
  [/面条|汤面|炒面|拌面|拉面|荞麦面|米粉|粉丝|河粉/, 'noodles'],
  [/西兰花|绿花椰/, 'broccoli'],
  [/菠菜/, 'spinach'],
  [/生菜|油麦菜/, 'lettuce'],
  [/青菜|芥蓝|白菜|菜心|油菜|空心菜|小青菜/, 'greens'],
]

function DishArt({ name }: { name: string }) {
  const icon = illustrations.find(([pattern]) => pattern.test(name))?.[1] ?? 'covered-dish'
  return (
    <svg aria-hidden="true" viewBox="0 0 64 48" className="h-8 w-11 shrink-0" strokeLinecap="round" strokeLinejoin="round">
      <use href={`${artwork}#${icon}`} />
    </svg>
  )
}

export function MealDishNames({ slot, name, illustrated = false }: { slot: PlanMeal['slot']; name: string; illustrated?: boolean }) {
  return (
    <span role="list" aria-label={`${slotLabels[slot]}菜品`} className="grid min-w-0 text-base leading-6 text-foreground">
      {splitMealName(name).map((dish, index) => (
        <span role="listitem" key={`${index}-${dish}`}
          className={illustrated ? 'flex min-h-10 items-center gap-3 text-[15px] font-medium @max-[19rem]:gap-2' : undefined}>
          {illustrated && <DishArt name={dish} />}
          <span className="min-w-0 text-pretty [overflow-wrap:anywhere]">{dish}</span>
        </span>
      ))}
    </span>
  )
}
