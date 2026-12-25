import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { AuthContext, type AuthenticatedRequest } from '@/auth/AuthContext'
import { MemoryCreateForm } from './MemoryCreateForm'

it('keeps the manual draft and reuses its request key after a failed save', async () => {
  const user = userEvent.setup()
  const saved = vi.fn()
  const memory = {
    id: '3beceea8-13e0-4081-95aa-7a607706067a', category: 'stable_preference',
    source_kind: 'user_maintained', canonical_text: '少油',
    created_at: '2026-09-01T00:00:00Z', updated_at: '2026-09-01T00:00:00Z',
  }
  const request = vi.fn<AuthenticatedRequest>()
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json(memory, { status: 201 }))
  render(
    <AuthContext.Provider value={{ login: vi.fn(), logout: vi.fn(), request, retryBootstrap: vi.fn(), status: 'authenticated' }}>
      <MemoryCreateForm memories={[]} onCancel={vi.fn()} onSaved={saved} />
    </AuthContext.Provider>,
  )
  const submit = screen.getByRole('button', { name: '保存偏好' })
  await user.click(screen.getByRole('button', { name: '不吃香菜' }))
  await user.click(screen.getByRole('radio', { name: '口味' }))
  expect(submit).toBeDisabled()
  await user.click(screen.getByRole('button', { name: '少油' }))
  await user.click(submit)
  expect(await screen.findByRole('alert')).toHaveTextContent('暂时无法保存')
  expect(screen.getByLabelText('偏好内容')).toHaveValue('少油')
  expect(saved).not.toHaveBeenCalled()
  await user.click(submit)
  expect(saved).toHaveBeenCalledWith(memory)
  expect(request).toHaveBeenCalledTimes(2)
  const keys = request.mock.calls.map(([path, init]) => {
    expect(path).toBe('/memories')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ category: 'stable_preference', canonical_text: '少油' })
    return new Headers(init?.headers).get('Idempotency-Key')
  })
  expect(keys[0]).toHaveLength(36)
  expect(keys[1]).toBe(keys[0])
})
