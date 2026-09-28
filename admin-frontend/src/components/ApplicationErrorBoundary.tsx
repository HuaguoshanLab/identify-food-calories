import { Component, type ReactNode } from 'react'
import { Button } from '@base-ui/react/button'

type Props = { children: ReactNode; reload?: () => void }
type State = { failed: boolean }

/** The fallback owns the whole failed tree; provider and lazy-route errors stay recoverable. */
export class ApplicationErrorBoundary extends Component<Props, State> {
  state: State = { failed: false }

  static getDerivedStateFromError(): State {
    return { failed: true }
  }

  private handlePreloadError = (event: Event) => {
    event.preventDefault()
    this.setState({ failed: true })
  }

  componentDidMount() {
    window.addEventListener('vite:preloadError', this.handlePreloadError)
  }

  componentWillUnmount() {
    window.removeEventListener('vite:preloadError', this.handlePreloadError)
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <main className="flex min-h-dvh items-center justify-center bg-background p-6 text-foreground">
        <section aria-labelledby="application-error-title" className="w-full max-w-md space-y-4 rounded-xl border border-border bg-card p-6" role="alert">
          <h1 className="text-xl font-semibold" id="application-error-title">页面暂时无法显示</h1>
          <p className="text-sm text-muted-foreground">请检查网络后重新加载页面。未保存的内容可能需要重新填写。</p>
          <Button className="min-h-11 rounded-xl bg-primary px-4 py-2 text-primary-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring" onClick={this.props.reload ?? (() => window.location.reload())} type="button">
            重新加载页面
          </Button>
        </section>
      </main>
    )
  }
}
