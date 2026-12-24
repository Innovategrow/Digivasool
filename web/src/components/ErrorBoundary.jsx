import { Component } from 'react';

// Shows a recoverable message instead of a blank white screen when a screen crashes (or when a new deploy
// removed the file of a screen that had not been opened yet).
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('Screen crashed:', error, info?.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    const update = /dynamically imported module|Importing a module script failed|Loading chunk|Failed to fetch/i
      .test(String(this.state.error?.message || ''));
    return (
      <div className="screen-container" role="alert" style={{ padding: '48px 24px', textAlign: 'center' }}>
        <h2 style={{ fontSize: 18, fontWeight: 800, marginBottom: 8 }}>
          {update ? 'A new version of the app is ready' : 'Something went wrong on this screen'}
        </h2>
        <p style={{ color: 'var(--text-2)', fontSize: 14, marginBottom: 20 }}>
          {update ? 'Reload to continue.' : 'Your data is safe. Reload the app to continue.'}
        </p>
        <button type="button" className="save-btn" style={{ maxWidth: 220, margin: '0 auto' }} onClick={() => window.location.reload()}>
          Reload
        </button>
      </div>
    );
  }
}
