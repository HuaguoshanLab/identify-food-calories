import { lazy, Suspense } from 'react'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApplicationErrorBoundary } from './ApplicationErrorBoundary'

afterEach(() => vi.restoreAllMocks())

describe('application failure recovery', () => {
  it('catches a rejected route import without exposing error details', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const BrokenRoute = lazy(() => Promise.reject(new Error('private internal failure')))
    const reload = vi.fn()
    render(<ApplicationErrorBoundary reload={reload}><Suspense fallback="加载中"><BrokenRoute /></Suspense></ApplicationErrorBoundary>)
    expect(await screen.findByRole('alert')).toHaveTextContent('页面暂时无法显示')
    expect(screen.queryByText('private internal failure')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '重新加载页面' }))
    expect(reload).toHaveBeenCalledOnce()
  })

  it('handles deployment preload failures and removes the listener on unmount', () => {
    const { unmount } = render(<ApplicationErrorBoundary><p>正常页面</p></ApplicationErrorBoundary>)
    expect(screen.getByText('正常页面')).toBeVisible()
    const failure = new Event('vite:preloadError', { cancelable: true })
    act(() => { window.dispatchEvent(failure) })
    expect(failure.defaultPrevented).toBe(true)
    expect(screen.getByRole('alert')).toBeVisible()
    expect(screen.queryByText('正常页面')).not.toBeInTheDocument()
    unmount()
    const later = new Event('vite:preloadError', { cancelable: true })
    window.dispatchEvent(later)
    expect(later.defaultPrevented).toBe(false)
  })
})
