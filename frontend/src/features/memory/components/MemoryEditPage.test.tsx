import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import { AuthContext, type AuthenticatedRequest } from '@/auth/AuthContext'
import { MemoryEditPage } from './MemoryEditPage'

it('only allows editing or deletion after a successful read and keeps the draft on save failure', async () => {
  const user = userEvent.setup()
  const id = '3beceea8-13e0-4081-95aa-7a607706067a'
  const request = vi.fn<AuthenticatedRequest>()
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json({
      id, category: 'avoidance', source_kind: 'user_statement', canonical_text: '不吃辣',
      created_at: '2026-09-01T00:00:00Z', updated_at: '2026-09-01T00:00:00Z',
    }))
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
  render(
    <MemoryRouter initialEntries={['/app/me/memories/' + id + '/edit']}>
      <AuthContext.Provider value={{ login: vi.fn(), logout: vi.fn(), request, retryBootstrap: vi.fn(), status: 'authenticated' }}>
        <Routes><Route path="/app/me/memories/:memoryId/edit" element={<MemoryEditPage />} /></Routes>
      </AuthContext.Provider>
    </MemoryRouter>,
  )
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  expect(await screen.findByRole('alert')).toHaveTextContent('无法加载这条记忆')
  expect(screen.queryByRole('button', { name: '删除这条记忆' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '重新尝试' }))
  const field = await screen.findByLabelText('偏好内容')
  expect(field).toHaveValue('不吃辣')
  await user.clear(field)
  await user.type(field, '不吃微辣')
  await user.click(screen.getByRole('button', { name: '保存修改' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('保存失败')
  expect(field).toHaveValue('不吃微辣')
  await user.click(screen.getByRole('button', { name: '删除这条记忆' }))
  await user.click(screen.getByRole('button', { name: '取消' }))
  expect(request).toHaveBeenCalledTimes(3)
  expect(request.mock.calls[2][1]?.method).toBe('PATCH')
})
