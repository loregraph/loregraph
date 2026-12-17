import { Component, type ReactNode } from "react";
import { AlertIcon, LogoMark } from "./Icons";

type BlankStateProps = {
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
  problem?: boolean;
  /** Use 1 when the state replaces a whole screen. */
  level?: 1 | 2;
  /** Use "div" inside an element that is already the page's main region. */
  as?: "main" | "div";
};

/** Fills a screen area that has nothing to show: no selection, no data, a missing item, or a failed load. */
export function BlankState({ title, children, actions, problem = false, level = 2, as: Region = "main" }: BlankStateProps) {
  const Heading = level === 1 ? "h1" : "h2";
  return <Region className="panel blank-state" data-problem={problem || undefined}>
    {problem ? <AlertIcon /> : <LogoMark size={28} />}
    {/* The alert wraps only the text, so the region keeps its landmark and the buttons aren't announced. */}
    <div className="blank-state-message" role={problem ? "alert" : undefined}>
      <Heading>{title}</Heading>
      {children && <p>{children}</p>}
    </div>
    {actions && <div className="actions-row">{actions}</div>}
  </Region>;
}

/** Reports a failed request inside a smaller area, such as a list, with a way to try again. */
export function ErrorNotice({ message, onRetry, retryLabel = "Try again" }: {
  message: string; onRetry?: () => void; retryLabel?: string;
}) {
  return <div className="error" role="alert">
    <p>{message}</p>
    {onRetry && <button type="button" onClick={onRetry}>{retryLabel}</button>}
  </div>;
}

/** Replaces a screen that crashed while rendering, so the masthead and navigation keep working. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return <BlankState problem level={1} title="This screen stopped working"
      actions={<button className="primary" onClick={() => window.location.reload()}>Reload page</button>}>
      LoreGraph hit an unexpected problem while showing this screen. Reloading usually fixes it.
    </BlankState>;
  }
}
