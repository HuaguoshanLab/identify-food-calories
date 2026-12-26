import { describe, expect, it } from 'vitest'
import { formatFoodName } from './foodName'

describe('past meal labels', () => {
  it.each([
    ['水煮 煮蛋', '水煮蛋'],
    ['清蒸  蒸鱼', '清蒸鱼'],
    ['红烧 烧排骨', '红烧排骨'],
    ['水煮蛋', '水煮蛋'],
    ['炒饭 炒面', '炒饭 炒面'],
    ['水煮 鸡蛋', '水煮 鸡蛋'],
    ['roast chicken', 'roast chicken'],
  ])('only joins overlapping preparation verbs in %s', (value, expected) => {
    expect(formatFoodName(value)).toBe(expected)
  })
})
