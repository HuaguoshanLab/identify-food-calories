import { MemoryRouter } from 'react-router-dom'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AuthContext, type AuthContextValue } from '@/auth/AuthContext'
import { AnalyzePage } from './AnalyzePage'

function renderPage(request: AuthContextValue['request'] = vi.fn(async () => new Response('{}', { status: 500 }))) {
  return render(<MemoryRouter><AuthContext.Provider value={{ login: vi.fn(), logout: vi.fn(), request, retryBootstrap: vi.fn(), status: 'authenticated' }}><AnalyzePage /></AuthContext.Provider></MemoryRouter>)
}

async function useTextInput(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: '改为文字描述这餐' }))
}

describe('AnalyzePage', () => {
  afterEach(() => window.history.replaceState({}, '', '/'))

  it('处理中断线时原描述只重新读取当前分析，改过的描述仍可单独发起', async () => {
    const user = userEvent.setup()
    const id = '11111111-1111-4111-8111-111111111111'
    const posted: string[] = []
    let reads = 0
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      if (path === '/agent/threads' && init?.method === 'POST') {
        posted.push(JSON.parse(String(init.body)).input_text)
        return Response.json({ thread_id: id, revision: 1, status: 'partial' }, { status: 201 })
      }
      if (path === '/agent/threads/' + id) reads++
      return new Response(null, { status: 503 })
    })
    renderPage(request)
    await useTextInput(user)
    const description = screen.getByLabelText('餐食描述')
    await user.type(description, '米饭 100 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    await waitFor(() => expect(reads).toBe(1))
    await user.type(description, ' ')
    await user.click(screen.getByRole('button', { name: '刷新分析进度' }))
    await waitFor(() => expect(reads).toBe(2))
    expect(posted).toEqual(['米饭 100 克'])
    await user.clear(description)
    await user.type(description, '水煮蛋 50 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    expect(posted).toEqual(['米饭 100 克', '水煮蛋 50 克'])
  })

  it('points out only the suggested estimate and allows a report without a clarification', async () => {
    const user = userEvent.setup()
    const threadId = '11111111-1111-4111-8111-111111111111'
    window.history.replaceState({}, '', `/app/analyze?thread=${threadId}`)
    const request = vi.fn(async (path: string) => path.endsWith('/events') ? new Response('') : Response.json({
      thread_id: threadId, status: 'completed', revision: 1,
      report: {
        items: [
          { item_id: 'one', name: '果仁', grams: '35', energy_kcal: '210', is_estimated: true, check_portion: true },
          { item_id: 'two', name: '鸡蛋', grams: '50', energy_kcal: '75', is_estimated: true },
          { item_id: 'three', name: '面包', grams: '40', energy_kcal: '100', is_estimated: false, check_portion: true },
        ],
        questions: [], totals: { energy_kcal: '385' },
      },
    }))
    renderPage(request)
    const hint = await screen.findByText(/建议核对份量/)
    expect(hint.closest('article')).toHaveTextContent('果仁')
    expect(screen.queryByLabelText('集中补充信息')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '确认并保存' })).toBeEnabled()
    expect(request.mock.calls.some(([path]) => path.endsWith('/input'))).toBe(false)
    await user.click(screen.getByRole('button', { name: '调整食物' }))
    expect(screen.queryByText(/建议核对份量/)).not.toBeInTheDocument()
  })

  it('waits for the worker to resume before replaying events after a portion answer', async () => {
    const user = userEvent.setup()
    const threadId = '11111111-1111-4111-8111-111111111111'
    const waiting = { thread_id: threadId, status: 'waiting', revision: 1, report: {
      questions: [{ item_id: 'rice', field: 'grams', message: '吃了多少米饭？', candidates: [] }],
    } }
    let submissions = 0
    let reads = 0
    let resumedStream = false
    const request = vi.fn(async (path: string) => {
      if (path.endsWith('/input')) {
        submissions += 1
        return Response.json({ thread_id: threadId, status: 'waiting' }, { status: 202 })
      }
      if (path.endsWith('/events')) {
        if (submissions && reads >= 3) resumedStream = true
        return new Response('')
      }
      if (!submissions || ++reads < 3) return Response.json(waiting)
      if (!resumedStream) return Response.json({ thread_id: threadId, revision: 1, status: 'partial' })
      return Response.json({ thread_id: threadId, revision: 1, status: 'completed', report: {
        items: [{ item_id: 'rice', name: '米饭', grams: '80', energy_kcal: '104.0', is_estimated: true }],
        totals: { energy_kcal: '104.0' },
      } })
    })
    renderPage(request)
    await useTextInput(user)
    await user.type(screen.getByLabelText('餐食描述'), '米饭')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    await user.type(await screen.findByLabelText('份量或克数'), '半碗')
    await user.click(screen.getByRole('button', { name: '提交补充信息' }))
    expect(await screen.findByLabelText('估算总热量')).toHaveTextContent('104.0')
    expect(submissions).toBe(1)
  })

  it('keeps a rejected weight editable and sends complete units for clarification and correction', async () => {
    const user = userEvent.setup()
    const threadId = '11111111-1111-4111-8111-111111111111'
    const waiting = { thread_id: threadId, status: 'waiting', revision: 1, report: {
      questions: [{ item_id: 'rice-1', field: 'grams', message: '请补充米饭重量。', candidates: [] }],
      understood_items: [{ item_id: 'rice-1', name: '米饭', grams: null }],
    } }
    const completed = { thread_id: threadId, status: 'completed', revision: 2, report: {
      items: [{ item_id: 'rice-1', name: '米饭', grams: '100', energy_kcal: '130.0' }],
      totals: { energy_kcal: '130.0' },
    } }
    let accepted = false
    let correctionAccepted = false
    let eventStreamRequests = 0
    const payloads: Array<Record<string, Record<string, { grams: string }>>> = []
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      if (path.endsWith('/events')) {
        eventStreamRequests += 1
        return new Response('')
      }
      if (path.endsWith('/input')) {
        const payload = JSON.parse(JSON.parse(String(init?.body)).text)
        payloads.push(payload)
        if (payload.answers?.['rice-1']?.grams === '100kg') return new Response(JSON.stringify({ error: {
          code: 'INVALID_WEIGHT', message: '换算后的单项重量必须大于 0 且不超过 2000 克，请更正后提交。', request_id: '22222222-2222-4222-8222-222222222222',
        } }), { status: 422 })
        accepted = true
        correctionAccepted = Boolean(payload.corrections)
        return new Response(JSON.stringify({ thread_id: threadId, status: 'completed' }), { status: 202 })
      }
      return new Response(JSON.stringify(correctionAccepted
        ? { thread_id: threadId, status: 'partial', revision: 3 }
        : accepted ? completed : waiting))
    })
    renderPage(request)
    await useTextInput(user)
    await user.type(screen.getByLabelText('餐食描述'), '米饭')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    await user.type(await screen.findByLabelText('份量或克数'), '100kg')
    await user.click(screen.getByRole('button', { name: '提交补充信息' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('不超过 2000 克')
    expect(screen.getByLabelText('份量或克数')).toHaveValue('100kg')
    expect(screen.queryByText('图片未能识别')).not.toBeInTheDocument()
    await user.clear(screen.getByLabelText('份量或克数'))
    await user.type(screen.getByLabelText('份量或克数'), '0.1kg')
    await user.click(screen.getByRole('button', { name: '提交补充信息' }))
    expect(await screen.findByText('估算总热量')).toBeInTheDocument()
    expect(screen.getByText('130.0', { exact: true })).toBeInTheDocument()
    expect(payloads[1].answers['rice-1'].grams).toBe('0.1kg')
    await user.click(screen.getByRole('button', { name: '调整食物' }))
    await user.click(screen.getByRole('button', { name: '文字修正' }))
    await user.type(screen.getByLabelText('修正或排除项目'), '米饭改为1斤')
    await user.click(screen.getByRole('button', { name: '应用修正' }))
    await waitFor(() => expect(payloads[2].corrections['rice-1'].grams).toBe('1斤'))
    await waitFor(() => expect(eventStreamRequests).toBeGreaterThanOrEqual(2))
    expect(screen.queryByLabelText('修正或排除项目')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '确认并保存' })).toBeDisabled()
    expect(screen.getByText('130.0', { exact: true })).toBeInTheDocument()
  })

  it('does not label a text analysis failure as an image recognition failure', async () => {
    window.history.replaceState({}, '', '/app/analyze?thread=11111111-1111-4111-8111-111111111111')
    renderPage(vi.fn(async (path: string) => path.endsWith('/events') ? new Response('') : new Response(JSON.stringify({
      thread_id: '11111111-1111-4111-8111-111111111111', status: 'retryable', revision: 2, recovery_code: 'ANALYSIS_NOT_COMPLETED',
    }))))
    expect(await screen.findByRole('alert')).toHaveTextContent('本次餐食分析未完成')
    expect(screen.queryByText('图片未能识别')).not.toBeInTheDocument()
  })
  it('offers recovery when a terminal-looking snapshot has not delivered its questions or report', async () => {
    const threadId = '11111111-1111-4111-8111-111111111111'
    window.history.replaceState({}, '', `/app/analyze?thread=${threadId}`)
    renderPage(vi.fn(async (path: string) => path.endsWith('/events')
      ? new Response('')
      : new Response(JSON.stringify({ thread_id: threadId, status: 'waiting', revision: 2 }))))

    expect(await screen.findByRole('alert')).toHaveTextContent('分析内容尚未同步')
    expect(screen.getByRole('button', { name: '重新加载分析结果' })).toBeInTheDocument()
  })
  it('switches from image upload to a labelled text input without inventing a report', async () => {
    renderPage()
    const user = userEvent.setup()
    expect(screen.getByRole('button', { name: '改为文字描述这餐' })).toBeInTheDocument()
    await useTextInput(user)
    expect(screen.getByLabelText('餐食描述')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '改为上传图片' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('餐食描述'), '米饭 100 克')
    await user.click(screen.getByRole('button', { name: '改为上传图片' }))
    await useTextInput(user)
    expect(screen.getByLabelText('餐食描述')).toHaveValue('米饭 100 克')
    await user.click(screen.getByRole('button', { name: '清空' }))
    expect(screen.getByLabelText('餐食描述')).toHaveValue('')
    expect(screen.getByLabelText('餐食描述')).toHaveFocus()
    expect(screen.queryByRole('region', { name: '营养分析报告' })).not.toBeInTheDocument()
  })

  it('explains empty and too-long descriptions next to the input', async () => {
    const user = userEvent.setup({ applyAccept: false })
    renderPage()
    await useTextInput(user)
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    expect(screen.getByText('请先描述这餐吃了什么。')).toBeInTheDocument()
    await user.click(screen.getByLabelText('餐食描述'))
    await user.paste('a'.repeat(1001))
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    expect(screen.getByText('描述最多可输入 1000 个字符。')).toBeInTheDocument()
  })

  it('uploads an image through the generated multipart contract and discloses estimated weight', async () => {
    const user = userEvent.setup()
    const threadId = '11111111-1111-4111-8111-111111111111'
    const originalCreateObjectUrl = URL.createObjectURL
    const originalRevokeObjectUrl = URL.revokeObjectURL
    Object.defineProperties(URL, {
      createObjectURL: { configurable: true, value: vi.fn(() => 'blob:meal-preview') },
      revokeObjectURL: { configurable: true, value: vi.fn() },
    })
    let eventStreamRequests = 0
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      void init
      if (path.endsWith('/events')) {
        eventStreamRequests += 1
        return new Response('')
      }
      if (path === '/agent/threads/image') return new Response(JSON.stringify({ thread_id: threadId, status: 'partial', revision: 0 }), { status: 201 })
      if (path.endsWith('/images')) return new Response(JSON.stringify({ thread_id: threadId, image_id: '22222222-2222-4222-8222-222222222222', status: 'completed' }), { status: 202 })
      if (path === `/agent/threads/${threadId}`) return new Response(JSON.stringify({
        thread_id: threadId, status: 'completed', revision: 1,
        report: { items: [{ item_id: 'rice-1', name: '米饭', grams: '100', energy_kcal: '130.0', protein_g: '2.7', fat_g: '0.3', carbohydrate_g: '28.0', is_estimated: true }], totals: { energy_kcal: '130.0', protein_g: '2.7', fat_g: '0.3', carbohydrate_g: '28.0' } },
      }), { status: 200 })
      return new Response('', { status: 500 })
    })
    renderPage(request)

    await user.upload(screen.getByLabelText('从相册选择上传'), new File(['meal'], 'meal.jpg', { type: 'image/jpeg' }))

    expect(await screen.findByRole('img', { name: '已选择的餐食图片' })).toHaveAttribute('src', 'blob:meal-preview')
    expect(screen.queryByText(/已选择：/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '移除已选图片' }))
    expect(screen.queryByRole('img', { name: '已选择的餐食图片' })).not.toBeInTheDocument()
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:meal-preview')
    expect(screen.getByRole('button', { name: '从相册选择' })).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: '食物明细' })).toBeInTheDocument()
    expect(screen.getByText('估算重量')).toBeInTheDocument()
    expect(screen.queryByText('估算重量，可能与实际份量存在偏差。')).not.toBeInTheDocument()
    const upload = request.mock.calls.find(([path]) => String(path).endsWith('/images'))
    expect(upload?.[0]).toBe(`/agent/threads/${threadId}/images`)
    expect(upload?.[1]?.body).toBeInstanceOf(FormData)
    expect(new Headers(upload?.[1]?.headers).get('Idempotency-Key')).toMatch(/^image-/)
    await waitFor(() => expect(eventStreamRequests).toBeGreaterThanOrEqual(1))
    Object.defineProperties(URL, {
      createObjectURL: { configurable: true, value: originalCreateObjectUrl },
      revokeObjectURL: { configurable: true, value: originalRevokeObjectUrl },
    })
  })

  it('shows service rejection without blaming image safety', async () => {
    const user = userEvent.setup()
    const threadId = '11111111-1111-4111-8111-111111111111'
    const request = vi.fn(async (path: string) => {
      if (path.endsWith('/images')) return new Response(JSON.stringify({ error: {
        code: 'AGENT_RUNTIME_UNAVAILABLE', message: '当前分析服务暂不可用，请稍后重试。', request_id: '22222222-2222-4222-8222-222222222222',
      } }), { status: 503 })
      return new Response(JSON.stringify({ thread_id: threadId, status: 'partial', revision: 0 }))
    })
    renderPage(request)
    await user.upload(screen.getByLabelText('从相册选择上传'), new File(['meal'], 'meal.jpg', { type: 'image/jpeg' }))
    expect(await screen.findByText('当前分析服务暂不可用，请稍后重试。')).toBeInTheDocument()
    expect(screen.getByText('本次图片分析未完成')).toBeInTheDocument()
    expect(screen.queryByText('这张图片无法安全分析')).not.toBeInTheDocument()
  })

  it('keeps unsupported files local and places the safe error beside upload controls', async () => {
    const user = userEvent.setup({ applyAccept: false })
    const request = vi.fn()
    renderPage(request)

    await user.upload(screen.getByLabelText('从相册选择上传'), new File(['not-an-image'], 'meal.txt', { type: 'text/plain' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('请选择 JPG、PNG 或 WebP 格式的餐食图片。')
    expect(screen.queryByText('正在检查图片')).not.toBeInTheDocument()
    expect(request).not.toHaveBeenCalled()
  })

  it.each([[0, '图片文件为空'], [10 * 1024 * 1024 + 1, '图片超过 10 MB 限制']] as const)(
    'rejects a %i byte file before preview or network and keeps the picker available',
    async (size, message) => {
      const user = userEvent.setup()
      const request = vi.fn()
      renderPage(request)
      await user.upload(screen.getByLabelText('从相册选择上传'), new File([new Uint8Array(size)], 'meal.png', { type: 'image/png' }))
      expect(await screen.findByRole('alert')).toHaveTextContent(message)
      expect(screen.getByRole('button', { name: '从相册选择' })).toBeEnabled()
      expect(screen.queryByRole('img', { name: '已选择的餐食图片' })).not.toBeInTheDocument()
      expect(screen.queryByText('正在检查图片')).not.toBeInTheDocument()
      expect(request).not.toHaveBeenCalled()
    },
  )

  it.each([413, 422])('requires a new image after HTTP %i and never retries the invalid file', async (status) => {
    const user = userEvent.setup()
    const request = vi.fn(async (path: string) => {
      if (path.endsWith('/events')) return new Response('')
      if (path.endsWith('/images')) return status === 413
        ? new Response('<html>413</html>', { status })
        : Response.json({ error: { code: 'IMAGE_DECODE_INVALID', message: '图片无法安全解析，请重新选择图片。', request_id: '22222222-2222-4222-8222-222222222222' } }, { status })
      return Response.json({ thread_id: '11111111-1111-4111-8111-111111111111', status: 'partial', revision: 0 })
    })
    renderPage(request)
    await user.upload(screen.getByLabelText('从相册选择上传'), new File(['bad'], 'meal.png', { type: 'image/png' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(status === 413 ? '请压缩图片' : '图片无法安全解析')
    expect(screen.getByRole('button', { name: '从相册选择' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: '重新尝试' })).not.toBeInTheDocument()
    expect(screen.queryByText('正在识别菜品')).not.toBeInTheDocument()
    expect(request.mock.calls.filter(([path]) => path.endsWith('/images'))).toHaveLength(1)
  })

  it.each(['VISION_ANALYSIS_FAILED', 'RUNTIME_FAILURE', 'CHECKPOINT_PERSIST_FAILED'])('retries a failed image (%s) with the selected file and a new command, without switching to text', async (recoveryCode) => {
    const user = userEvent.setup()
    const threadIds = ['11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222']
    let created = 0
    const uploaded = new Set<string>()
    let releaseRetry: (() => void) | undefined
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      if (path.endsWith('/events')) return new Response('')
      if (path === '/agent/threads/image') {
        const threadId = threadIds[created++]
        if (created === 2) await new Promise<void>((resolve) => { releaseRetry = resolve })
        return new Response(JSON.stringify({ thread_id: threadId, status: 'partial', revision: 0 }), { status: 201 })
      }
      const threadId = path.split('/')[3]
      if (path.endsWith('/images')) {
        uploaded.add(threadId)
        return new Response(JSON.stringify({ thread_id: threadId, image_id: threadId, status: 'partial' }), { status: 202 })
      }
      void init
      return new Response(JSON.stringify(!uploaded.has(threadId)
        ? { thread_id: threadId, status: 'partial', revision: 0 }
        : threadId === threadIds[0]
          ? { thread_id: threadId, status: 'retryable', revision: 1, recovery_code: recoveryCode }
          : { thread_id: threadId, status: 'completed', revision: 1, report: { items: [{ name: '米饭', grams: '100' }], totals: { energy_kcal: '130' } } }))
    })
    renderPage(request)
    await user.upload(screen.getByLabelText('从相册选择上传'), new File(['meal'], 'meal.jpg', { type: 'image/jpeg' }))
    await screen.findByRole('alert')
    const retryRegion = recoveryCode === 'VISION_ANALYSIS_FAILED' ? screen.getByRole('region', { name: '分析进度' }) : screen.getByRole('alert')
    await user.click(within(retryRegion).getByRole('button', { name: '重新尝试' }))

    await waitFor(() => expect(created).toBe(2))
    expect(screen.queryByLabelText('餐食描述')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '改为文字描述这餐' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: '重新尝试' })).not.toBeInTheDocument()
    releaseRetry?.()

    expect(await screen.findByText('估算总热量')).toBeInTheDocument()
    const uploads = request.mock.calls.filter(([path]) => path.endsWith('/images'))
    expect(uploads).toHaveLength(2)
    expect(uploads[1][0]).toBe(`/agent/threads/${threadIds[1]}/images`)
    const originalFile = (uploads[0][1]?.body as FormData).get('image') as File
    const retriedFile = (uploads[1][1]?.body as FormData).get('image') as File
    expect(retriedFile.name).toBe(originalFile.name)
    expect(retriedFile.size).toBe(originalFile.size)
    expect(retriedFile.type).toBe(originalFile.type)
    expect(retriedFile).toBe(originalFile)
    expect(new Headers(uploads[1][1]?.headers).get('Idempotency-Key')).not.toBe(new Headers(uploads[0][1]?.headers).get('Idempotency-Key'))
    expect(request.mock.calls.some(([path]) => path === '/agent/threads')).toBe(false)
  })

  it('still retries a text analysis with the original description', async () => {
    const user = userEvent.setup()
    let submissions = 0
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      if (path.endsWith('/events')) return new Response('')
      if (init?.method === 'POST') submissions += 1
      return new Response(JSON.stringify({
        thread_id: '11111111-1111-4111-8111-111111111111', revision: submissions,
        ...(submissions < 2 ? { status: 'retryable', recovery_code: 'ANALYSIS_NOT_COMPLETED' }
          : { status: 'completed', report: { items: [{ name: '米饭', grams: '100' }], totals: { energy_kcal: '130' } } }),
      }))
    })
    renderPage(request)
    await useTextInput(user)
    await user.type(screen.getByLabelText('餐食描述'), '米饭 100 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    await user.click(await screen.findByRole('button', { name: '重新尝试' }))

    expect(await screen.findByText('估算总热量')).toBeInTheDocument()
    const commands = request.mock.calls.filter(([path, init]) => path === '/agent/threads' && init?.method === 'POST')
    expect(commands).toHaveLength(2)
    expect(JSON.parse(String(commands[1][1]?.body))).toEqual({ input_text: '米饭 100 克' })
  })

  it('asks for a new image after reload when the original file is no longer available', async () => {
    const user = userEvent.setup()
    window.history.replaceState({}, '', '/app/analyze?thread=11111111-1111-4111-8111-111111111111')
    const request = vi.fn(async (path: string) => path.endsWith('/events') ? new Response('') : new Response(JSON.stringify({
      thread_id: '11111111-1111-4111-8111-111111111111', status: 'retryable', revision: 1, recovery_code: 'VISION_ANALYSIS_FAILED',
    })))
    renderPage(request)
    await user.click(await screen.findByRole('button', { name: '重新尝试' }))

    expect(await screen.findByText('请重新选择餐食图片后重试。')).toBeInTheDocument()
    expect(screen.queryByLabelText('餐食描述')).not.toBeInTheDocument()
    expect(request.mock.calls.some(([path]) => path === '/agent/threads/image' || path === '/agent/threads')).toBe(false)
  })

  it('does not leave an old running summary beside a terminal image failure', async () => {
    const threadId = '11111111-1111-4111-8111-111111111111'
    window.history.replaceState({}, '', `/app/analyze?thread=${threadId}`)
    const request = vi.fn(async (path: string) => {
      if (path.endsWith('/events')) return new Response('', { status: 200 })
      return new Response(JSON.stringify({ thread_id: threadId, status: 'retryable', revision: 2, report: null, recovery_code: 'VISION_ANALYSIS_FAILED' }))
    })
    renderPage(request)

    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('本次分析暂未完成'))
    expect(screen.getByRole('alert')).toHaveTextContent('图片未能识别')
    expect(screen.queryByText('分析任务正在运行。')).not.toBeInTheDocument()
  })

  it('updates the selected meal slot and resets it for a new analysis', async () => {
    const user = userEvent.setup()
    let run = 0
    const request = vi.fn(async (path: string) => {
      if (path.endsWith('/events')) return new Response('')
      if (path === '/agent/threads') run += 1
      return new Response(JSON.stringify({
        thread_id: run === 1 ? '11111111-1111-4111-8111-111111111111' : '22222222-2222-4222-8222-222222222222',
        status: 'completed', revision: 1,
        report: { items: [{ name: '米饭', grams: '100', energy_kcal: '130' }], totals: { energy_kcal: '130' } },
      }))
    })
    renderPage(request)
    await useTextInput(user)
    await user.type(screen.getByLabelText('餐食描述'), '米饭 100 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    await user.click(await screen.findByRole('button', { name: /调整$/ }))
    const initial = screen.getByRole('radio', { checked: true }).parentElement!.textContent!
    const alternative = initial === '早餐' ? '午餐' : '早餐'
    await user.click(screen.getByRole('radio', { name: alternative }))
    expect(screen.getByRole('radio', { name: alternative })).toBeChecked()
    expect(screen.getByRole('radio', { name: initial })).not.toBeChecked()
    await user.click(screen.getByRole('button', { name: '重新分析' }))
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    await waitFor(() => expect(run).toBe(2))
    await user.click(await screen.findByRole('button', { name: /调整$/ }))
    await waitFor(() => expect(screen.getByRole('radio', { name: initial })).toBeChecked())
    expect(screen.getByRole('radio', { name: alternative })).not.toBeChecked()
  })

  it('renders authoritative nutrition values with Chinese controlled-food display names', async () => {
    const user = userEvent.setup()
    const request = vi.fn(async () => new Response(JSON.stringify({
      thread_id: '11111111-1111-4111-8111-111111111111', status: 'completed', revision: 1,
      report: { items: [
        { item_id: 'rice-1', name: 'Rice, white, long-grain, regular, cooked, enriched', grams: '100', energy_kcal: '130.0' },
        { item_id: 'chicken-1', name: 'Chicken breast, cooked, skinless', grams: '120', energy_kcal: '198.0' },
      ], totals: { energy_kcal: '328.0', protein_g: '39.9', fat_g: '4.6', carbohydrate_g: '28.2' }, disclaimer: '普通饮食参考，不替代医疗建议。' },
    }), { status: 201 }))
    renderPage(request)
    await useTextInput(user)
    await user.type(screen.getByLabelText('餐食描述'), '米饭 100 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    expect(await screen.findByRole('heading', { name: '食物明细' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '米饭' })).toBeInTheDocument()
    expect(screen.getByText('100g · 130.0 kcal')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '鸡胸肉' })).toBeInTheDocument()
    expect(screen.getByText('120g · 198.0 kcal')).toBeInTheDocument()
    expect(screen.queryByText(/Rice, white/)).not.toBeInTheDocument()
    expect(screen.getByText('估算总热量')).toBeInTheDocument()
    expect(screen.getByText('328.0', { exact: true })).toBeInTheDocument()
  })

  it('keeps edits separate from saving, submits only changed items and allows cancel after rejection', async () => {
    const user = userEvent.setup()
    window.history.replaceState({}, '', '/app/analyze?thread=11111111-1111-4111-8111-111111111111')
    const changes: unknown[] = []
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      if (path.endsWith('/events')) return new Response('')
      if (path.endsWith('/input')) {
        changes.push(JSON.parse(JSON.parse(String(init?.body)).text))
        return Response.json({ error: {
          code: 'INVALID_WEIGHT', message: '重量超出范围', request_id: '22222222-2222-4222-8222-222222222222',
        } }, { status: 422 })
      }
      return Response.json({
        thread_id: '11111111-1111-4111-8111-111111111111', status: 'completed', revision: 1,
        report: { items: [
          { item_id: 'egg', name: '水煮蛋', grams: '50', energy_kcal: '72' },
          { item_id: 'bread', name: '面包', grams: '30', energy_kcal: '80' },
          { item_id: 'milk', name: '牛奶', grams: '250', energy_kcal: '150' },
        ], totals: { energy_kcal: '302' } },
      })
    })
    renderPage(request)
    await user.click(await screen.findByRole('button', { name: '调整食物' }))
    expect(screen.queryByRole('button', { name: '确认并保存' })).not.toBeInTheDocument()
    const weight = screen.getByLabelText('水煮蛋重量（克）')
    await user.clear(weight)
    await user.click(screen.getByRole('button', { name: '应用修正' }))
    expect(screen.getByRole('alert')).toHaveTextContent('请填写水煮蛋的重量')
    await user.type(weight, '3000')
    await user.click(screen.getByRole('button', { name: '排除面包' }))
    await user.click(screen.getByRole('button', { name: '排除牛奶' }))
    await user.click(screen.getByRole('button', { name: '恢复牛奶' }))
    await user.click(screen.getByRole('button', { name: '应用修正' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('重量超出范围')
    expect(changes).toEqual([{ corrections: { egg: { grams: '3000' }, bread: { exclude: true } } }])
    expect(weight).toHaveValue('3000')
    await user.click(screen.getByRole('button', { name: '取消' }))
    expect(screen.getByText('50g · 72 kcal')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '确认并保存' })).toBeEnabled()
    expect(request.mock.calls.some(([path]) => path === '/meal-records')).toBe(false)
  })

  it('does not present an all-unmatched meal as a complete zero-calorie report', async () => {
    const user = userEvent.setup()
    const request = vi.fn(async () => new Response(JSON.stringify({
      thread_id: '11111111-1111-4111-8111-111111111111', status: 'completed', revision: 1,
      report: {
        items: [],
        understood_items: [{ item_id: 'item-1', name: '目录外菜品', grams: '100' }],
        unaccounted_items: ['item-1'],
        is_partial: true,
        totals: { energy_kcal: '0.0', protein_g: '0.0', fat_g: '0.0', carbohydrate_g: '0.0' },
      },
    }), { status: 201 }))
    renderPage(request)
    await useTextInput(user)

    await user.type(screen.getByLabelText('餐食描述'), '目录外菜品 100 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))

    expect(await screen.findByText('无法生成营养报告')).toBeInTheDocument()
    expect(screen.getByText(/未计入食物：目录外菜品。/)).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: '营养分析报告' })).not.toBeInTheDocument()
    expect(screen.queryByText('合计 0.0 kcal')).not.toBeInTheDocument()
  })

  it('maps an unaccounted internal item id to its understood food name', async () => {
    const user = userEvent.setup()
    const request = vi.fn(async () => new Response(JSON.stringify({
      thread_id: '11111111-1111-4111-8111-111111111111', status: 'completed', revision: 1,
      report: {
        items: [],
        understood_items: [{ item_id: 'item_1', name: '米饭', grams: '100' }],
        unaccounted_items: ['item_1'],
        is_partial: true,
        totals: { energy_kcal: '0.0', protein_g: '0.0', fat_g: '0.0', carbohydrate_g: '0.0' },
      },
    }), { status: 201 }))
    renderPage(request)
    await useTextInput(user)

    await user.type(screen.getByLabelText('餐食描述'), '米饭 100 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))

    expect(await screen.findByText(/未计入食物：米饭。/)).toBeInTheDocument()
    expect(screen.queryByText('item_1', { exact: false })).not.toBeInTheDocument()
  })

  it('uses a safe label when an unaccounted item cannot be mapped', async () => {
    const user = userEvent.setup()
    const request = vi.fn(async () => new Response(JSON.stringify({
      thread_id: '11111111-1111-4111-8111-111111111111', status: 'completed', revision: 1,
      report: {
        items: [], unaccounted_items: ['item_1'], is_partial: true,
        totals: { energy_kcal: '0.0', protein_g: '0.0', fat_g: '0.0', carbohydrate_g: '0.0' },
      },
    }), { status: 201 }))
    renderPage(request)
    await useTextInput(user)

    await user.type(screen.getByLabelText('餐食描述'), '米饭 100 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))

    expect(await screen.findByText(/未计入食物：未能匹配的餐品。/)).toBeInTheDocument()
    expect(screen.queryByText('item_1', { exact: false })).not.toBeInTheDocument()
  })

  it('requires confirmation before closing the stream, cache, and thread after deletion', async () => {
    const user = userEvent.setup()
    const snapshotBody = {
        thread_id: '11111111-1111-4111-8111-111111111111', status: 'completed', revision: 1,
        report: { items: [], totals: { energy_kcal: '130.0', protein_g: '2.7', fat_g: '0.3', carbohydrate_g: '28.2' }, disclaimer: '普通饮食参考，不替代医疗建议。' },
    }
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      if (init?.method === 'DELETE') return new Response(JSON.stringify({ thread_id: snapshotBody.thread_id, status: 'deletion_pending', due_at: '2026-08-30T00:00:00Z' }), { status: 202 })
      return new Response(JSON.stringify(snapshotBody), { status: path === '/agent/threads' ? 201 : 200 })
    })
    renderPage(request)
    await useTextInput(user)
    await user.type(screen.getByLabelText('餐食描述'), '米饭 100 克')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    await user.click(await screen.findByRole('button', { name: '删除' }))
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(screen.getByText('数据将在 24 小时内删除。', { exact: false })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '确认删除' }))
    expect(await screen.findByText('删除请求已提交：分析、事件流和本地缓存已关闭，数据将在 24 小时内清理。')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: '营养分析报告' })).not.toBeInTheDocument()
    expect(request).toHaveBeenLastCalledWith('/agent/threads/11111111-1111-4111-8111-111111111111', { method: 'DELETE' })
  })

  it('presents one complete clarification batch without selecting a candidate by default', async () => {
    const user = userEvent.setup()
    const request = vi.fn(async () => new Response(JSON.stringify({
      thread_id: '11111111-1111-4111-8111-111111111111', status: 'waiting', revision: 1,
      report: {
        understood_items: [{ item_id: 'rice-1', name: '米饭', grams: null }],
        questions: [{
          item_id: 'rice-1', field: 'food', message: '请选择米饭对应的食物。',
          candidates: [
            { item_id: 'rice-1', food_id: '11111111-1111-4111-8111-111111111111', catalog_version: 'fdc-v1', label: '熟米饭' },
            { item_id: 'rice-1', food_id: '22222222-2222-4222-8222-222222222222', catalog_version: 'fdc-v1', label: '生米饭' },
          ],
        }],
        unaccounted_items: [], is_partial: false, waiting_input: true,
      },
    }), { status: 201 }))
    renderPage(request)
    await useTextInput(user)

    await user.type(screen.getByLabelText('餐食描述'), '米饭')
    await user.click(screen.getByRole('button', { name: '开始分析' }))

    expect(await screen.findByRole('heading', { name: '需要补充的信息' })).toBeInTheDocument()
    expect(screen.getByText('已理解的项目')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '熟米饭' })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: '生米饭' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('submits the offered catalog version with a selected food candidate', async () => {
    const user = userEvent.setup()
    const threadId = '11111111-1111-4111-8111-111111111111'
    const candidate = { item_id: 'beef-1', food_id: '22222222-2222-4222-8222-222222222222', catalog_version: 'controlled-recipes.v2', label: '风干牛肉（not_specified）' }
    const waiting = { thread_id: threadId, status: 'waiting', revision: 1, report: {
      questions: [{ item_id: 'beef-1', field: 'food', message: '请选择候选食物。', candidates: [candidate] }],
      understood_items: [{ item_id: 'beef-1', name: '牛肉干', grams: '100' }],
    } }
    const completed = { thread_id: threadId, status: 'completed', revision: 2, report: {
      items: [{ item_id: 'beef-1', name: '风干牛肉', grams: '100', energy_kcal: '250.0' }], totals: { energy_kcal: '250.0' },
    } }
    let resumed = false
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      if (path.endsWith('/events')) return new Response('')
      if (path.endsWith('/input')) {
        expect(JSON.parse(JSON.parse(String(init?.body)).text)).toEqual({
          answers: { 'beef-1': { candidate_id: candidate.food_id, catalog_version: candidate.catalog_version } },
        })
        resumed = true
        return new Response(JSON.stringify({ thread_id: threadId, status: 'completed' }), { status: 202 })
      }
      return new Response(JSON.stringify(resumed ? completed : waiting), { status: path === '/agent/threads' ? 201 : 200 })
    })
    renderPage(request)
    await useTextInput(user)
    await user.type(screen.getByLabelText('餐食描述'), '牛肉干 100g')
    await user.click(screen.getByRole('button', { name: '开始分析' }))
    await user.click(await screen.findByRole('button', { name: '风干牛肉（not_specified）' }))
    await user.click(screen.getByRole('button', { name: '提交补充信息' }))
    expect(await screen.findByText('估算总热量')).toBeInTheDocument()
  })

  it('localizes known catalog candidate labels while preserving unknown labels', async () => {
    const user = userEvent.setup()
    const request = vi.fn(async () => new Response(JSON.stringify({
      thread_id: '11111111-1111-4111-8111-111111111111', status: 'waiting', revision: 1,
      report: {
        questions: [{
          item_id: 'rice-1', field: 'food', message: '请选择候选食物。',
          candidates: [
            { item_id: 'rice-1', food_id: '11111111-1111-4111-8111-111111111111', catalog_version: 'fdc-v1', label: 'Rice, white, long-grain, regular, cooked, enriched（cooked）' },
            { item_id: 'rice-1', food_id: '22222222-2222-4222-8222-222222222222', catalog_version: 'fdc-v1', label: 'Custom pantry label' },
          ],
        }],
        unaccounted_items: [], is_partial: false, waiting_input: true,
      },
    }), { status: 201 }))
    renderPage(request)
    await useTextInput(user)

    await user.type(screen.getByLabelText('餐食描述'), '米饭')
    await user.click(screen.getByRole('button', { name: '开始分析' }))

    expect(await screen.findByRole('button', { name: '米饭' })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Custom pantry label' })).toHaveAttribute('aria-pressed', 'false')
  })
})


it('确认保存提交明确早餐与补录时间，重复点击不会重复提交', async () => {
  const user = userEvent.setup()
  const thread = '11111111-1111-4111-8111-111111111111'
  const completed = { thread_id: thread, status: 'completed', revision: 1, report: { items: [{ item_id: 'rice-1', name: '米饭', grams: '100', energy_kcal: '130' }], totals: { energy_kcal: '130' } } }
  let finish: (() => void) | undefined
  const request = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/events')) return new Response('')
    if (path === '/meal-records') {
      await new Promise<void>((resolve) => { finish = resolve })
      return new Response('{}', { status: 500 })
    }
    void init
    return new Response(JSON.stringify(completed), { status: 201 })
  })
  renderPage(request)
  await useTextInput(user)
  await user.type(screen.getByLabelText('餐食描述'), '米饭 100 克')
  await user.click(screen.getByRole('button', { name: '开始分析' }))
  await user.click(await screen.findByRole('button', { name: /调整$/ }))
  await user.click(screen.getByRole('radio', { name: '早餐' }))
  await user.clear(screen.getByLabelText('用餐时间'))
  await user.click(screen.getByRole('button', { name: /收起$/ }))
  await user.click(screen.getByRole('button', { name: '确认并保存' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('请选择用餐时间')
  expect(screen.getByLabelText('用餐时间')).toBeVisible()
  expect(request.mock.calls.some(([path]) => path === '/meal-records')).toBe(false)
  await user.type(screen.getByLabelText('用餐时间'), '2026-01-01T20:00')
  await user.dblClick(screen.getByRole('button', { name: '确认并保存' }))
  const calls = request.mock.calls.filter(([path]) => path === '/meal-records')
  expect(calls).toHaveLength(1)
  expect(JSON.parse(String(calls[0][1]?.body))).toMatchObject({ meal_slot: 'breakfast', consumed_at: new Date('2026-01-01T20:00').toISOString() })
  finish?.()
  expect(await screen.findByText('保存失败，请稍后重试。')).toBeInTheDocument()
  expect(screen.getByRole('radio', { name: '早餐' })).toBeChecked()
})


describe('meal detail clarification', () => {
  afterEach(() => window.history.replaceState({}, '', '/'))
  it.each([
    ['preparation', '明确做法的食物名称', '熟鸡胸肉', { name: '熟鸡胸肉' }],
    ['edible_portion', '实际食用的可食部克数', '0.12kg', { grams: '0.12kg' }],
  ] as const)('submits %s through the public input API', async (field, label, value, answer) => {
    const threadId = '11111111-1111-4111-8111-111111111111'
    window.history.replaceState({}, '', `/app/analyze?thread=${threadId}`)
    const payloads: unknown[] = []
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      if (path.endsWith('/events')) return new Response('')
      if (path.endsWith('/input')) {
        payloads.push(JSON.parse(JSON.parse(String(init?.body)).text))
        return new Response(JSON.stringify({ thread_id: threadId, status: 'waiting' }), { status: 202 })
      }
      return new Response(JSON.stringify({ thread_id: threadId, status: 'waiting', revision: 1, report: {
        questions: [{ item_id: 'chicken', field, message: '请补充餐食信息', candidates: [] }],
      } }))
    })
    renderPage(request)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText(label), value)
    await user.click(screen.getByRole('button', { name: '提交补充信息' }))
    await waitFor(() => expect(payloads).toEqual([{ answers: { chicken: answer } }]))
  })
})
