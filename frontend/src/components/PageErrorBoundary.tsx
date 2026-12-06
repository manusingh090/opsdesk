import { Component, type ErrorInfo, type ReactNode } from "react";
import { ErrorBox } from "./ui";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

/**
 * Catches a crash while rendering one page so the rest of the app (sidebar, sign out)
 * keeps working. Layout gives it a `key` per URL, so moving to another page resets it.
 */
export default class PageErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Page crashed while rendering", error, info.componentStack);
  }

  render(): ReactNode {
    if (this.state.error) {
      return (
        <ErrorBox
          message="This page failed to load. Try again, or open another page from the sidebar."
          onRetry={() => this.setState({ error: null })}
        />
      );
    }
    return this.props.children;
  }
}
