import { describe, expect, expectTypeOf, it, vi } from 'vitest'

import { createDietPlanningThread, submitAgentInput, uploadAgentMealImage, type AgentApiRequest } from './client.generated'

describe('Agent 客户端的幂等键', () => {
  it('创建计划时要求并发送幂等键，保留 JSON 请求体', async () => {
    expectTypeOf<Parameters<typeof createDietPlanningThread>['length']>().toEqualTypeOf<3>()
    const request = vi.fn<AgentApiRequest>().mockResolvedValue(new Response())
    const payload = { profile: {}, preferences: { confirmed: true } }
    await createDietPlanningThread(request, payload, 'plan-1')
    expect(request).toHaveBeenCalledWith('/agent/threads/diet-planning', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Idempotency-Key': 'plan-1', Prefer: 'respond-async' },
      body: JSON.stringify(payload),
    })
  })

  it('补充分析可省略幂等键，调整计划时原样发送调用方传入的键', async () => {
    const request = vi.fn<AgentApiRequest>().mockResolvedValue(new Response())
    const payload = { kind: 'description' as const, text: '调整份量' }
    await submitAgentInput(request, 'thread', payload)
    await submitAgentInput(request, 'thread', payload, 'adjust-1')
    const [withoutKey, withKey] = request.mock.calls
    expect(new Headers(withoutKey[1]?.headers).has('Idempotency-Key')).toBe(false)
    expect(new Headers(withKey[1]?.headers).get('Idempotency-Key')).toBe('adjust-1')
    for (const [path, init] of request.mock.calls) {
      expect(path).toBe('/agent/threads/thread/input')
      expect(init?.body).toBe(JSON.stringify(payload))
      expect(new Headers(init?.headers).get('Content-Type')).toBe('application/json')
      expect(new Headers(init?.headers).get('Prefer')).toBe('respond-async')
    }
  })

  it('图片上传要求幂等键，由浏览器生成 multipart 边界', async () => {
    expectTypeOf<Parameters<typeof uploadAgentMealImage>['length']>().toEqualTypeOf<4>()
    const request = vi.fn<AgentApiRequest>().mockResolvedValue(new Response())
    const image = new File(['meal'], 'meal.png', { type: 'image/png' })
    await uploadAgentMealImage(request, 'thread', image, 'image-1')
    const [, init] = request.mock.calls[0]
    expect(init?.headers).toEqual({ 'Idempotency-Key': 'image-1', Prefer: 'respond-async' })
    expect(init?.body).toBeInstanceOf(FormData)
    expect((init?.body as FormData).get('image')).toBe(image)
  })
})
