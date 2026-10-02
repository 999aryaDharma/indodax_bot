import React, { Component, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import "@cloudflare/kumo/styles/standalone";
import "./styles/tokens.css";
import "./styles/console.css";
import { App } from "./app/App";

class ErrorBoundary extends Component<
  { children: ReactNode },
  { error: Error | null }
> {
  state = { error: null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    const { error } = this.state;
    if (error) {
      return (
        <div
          style={{
            padding: "32px 24px",
            background: "#0d0f12",
            minHeight: "100vh",
            color: "#e7e9ed",
            fontFamily: "ui-monospace,monospace",
            fontSize: "13px",
          }}
        >
          <strong style={{ color: "#d87979", fontSize: "15px" }}>
            ⚠ Render error — check browser console for details
          </strong>
          <pre
            style={{
              marginTop: "16px",
              padding: "14px",
              background: "#171315",
              borderRadius: "6px",
              border: "1px solid #563b3b",
              color: "#eab4b4",
              fontSize: "11px",
              overflowX: "auto",
              whiteSpace: "pre-wrap",
            }}
          >
            {(error as Error).message}
            {"\n\n"}
            {(error as Error).stack}
          </pre>
          <button
            style={{
              marginTop: "16px",
              padding: "8px 16px",
              background: "#1b2027",
              border: "1px solid #353c47",
              borderRadius: "4px",
              color: "#e7e9ed",
              cursor: "pointer",
              fontSize: "12px",
            }}
            onClick={() => this.setState({ error: null })}
          >
            Retry
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </React.StrictMode>,
);
