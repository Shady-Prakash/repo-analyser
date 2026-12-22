import { Component } from "react";

/** Keeps one broken section from blanking the whole page. */
export default class ErrorBoundary extends Component {
  state = { error: null };
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error, info) { console.error(error, info.componentStack); }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <section className="panel error-panel" role="alert">
        <div className="error-icon" aria-hidden="true">!</div>
        <div>
          <h2>This part of the page hit a problem</h2>
          <p className="muted small">{String(this.state.error.message || this.state.error)}</p>
          <button type="button" className="ghost" onClick={() => this.setState({ error: null })}>Try again</button>
        </div>
      </section>
    );
  }
}
