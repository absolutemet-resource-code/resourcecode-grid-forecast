import { Component, type ReactNode } from 'react'

/** Keeps one failing page from blanking the whole app. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }
  static getDerivedStateFromError(error: Error) { return { error } }
  render() {
    if (!this.state.error) return this.props.children
    return (
      <div role="alert" className="rounded-xl border border-crit/40 bg-crit/10 p-5 text-sm">
        <p className="font-semibold text-crit">This page could not be shown.</p>
        <p className="mt-1">{this.state.error.message}</p>
        <button className="btn btn-sm mt-3" onClick={() => this.setState({ error: null })}>Try again</button>
      </div>
    )
  }
}
