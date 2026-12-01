import { Component } from 'react'
import type { ErrorInfo, ReactNode } from 'react'

type State = { failed: boolean }

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failed: false }

  static getDerivedStateFromError(): State {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(error, info.componentStack)
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="not-found" role="alert">
        <span className="eyebrow">ERROR</span>
        <h1>This page could not be displayed.</h1>
        <p>
          A newer version may have been deployed. Reloading usually fixes it.
        </p>
        <button
          type="button"
          className="primary-button"
          onClick={() => window.location.reload()}
        >
          Reload page
        </button>
      </div>
    )
  }
}
