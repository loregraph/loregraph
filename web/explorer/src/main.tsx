// Global styles load before any screen module so screen styles can refine them.
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/shell.css";
import "./styles/content.css";
import { lazy, Suspense, useCallback, useEffect, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { useResource, type Actor, type Module, type Navigate, type OpenGraph, type OpenRevision, type OpenTopic, type Topic } from "./api";
import { ActorsContext, CurrentActorContext } from "./Actors";
import { LogoMark } from "./Icons";
import { clearedFilters, Explorer } from "./Learnings";
import { Reviews } from "./Reviews";
import { BlankState, ErrorBoundary } from "./States";

const GraphView = lazy(() => import("./Graph").then(({ GraphView }) => ({ default: GraphView })));

const pages = [
  { value: "explorer", label: "Learnings" },
  { value: "graph", label: "Graph" },
  { value: "review", label: "Review queue" },
  { value: "history", label: "History" },
] as const;

type NavigationChanges = Parameters<Navigate>[0];

function screenNameFor(signedOut: boolean, unknownView: boolean, view: string) {
  if (signedOut) return "Sign in";
  if (unknownView) return "Page not found";
  return pages.find(({ value }) => value === view)?.label;
}

function navigationPath(changes: NavigationChanges) {
  const url = new URL(window.location.href);
  for (const [key, value] of Object.entries(changes)) {
    if (value === null) url.searchParams.delete(key);
    else url.searchParams.set(key, String(value));
  }
  return url.pathname + url.search + url.hash;
}

function MastheadLink({ changes, navigate, current, className, children }: {
  changes: NavigationChanges;
  navigate: Navigate;
  current?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return <a href={navigationPath(changes)} aria-current={current ? "page" : undefined} className={className}
    onClick={(event) => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      // Plain clicks keep the current app session. Modified clicks use the link normally.
      event.preventDefault();
      navigate(changes);
    }}>
    {children}
  </a>;
}

function App() {
  const [location, setLocation] = useState(window.location.search);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const update = () => setLocation(window.location.search);
    window.addEventListener("popstate", update);
    return () => window.removeEventListener("popstate", update);
  }, []);
  const params = new URLSearchParams(location);
  const requestedView = params.get("view");
  const view = pages.find(({ value }) => value === requestedView)?.value ?? "explorer";
  const unknownView = requestedView !== null && !pages.some(({ value }) => value === requestedView);
  const navigate = useCallback<Navigate>((changes, replace = false) => {
    const next = navigationPath(changes);
    if (next === window.location.pathname + window.location.search + window.location.hash) return;
    window.history[replace ? "replaceState" : "pushState"](null, "", next);
    setLocation(window.location.search);
  }, []);
  const openRevision = useCallback<OpenRevision>(({ learning_id, revision }) => navigate({
    view: null, learning: learning_id, revision, related: null,
    node: null, nodeId: null, nodeRevision: null,
  }), [navigate]);
  const openGraph = useCallback<OpenGraph>((focus) => navigate({
    view: "graph", node: focus.kind, nodeId: focus.identifier,
    nodeRevision: focus.kind === "revision" ? focus.revision : null,
  }), [navigate]);
  const openTopic = useCallback<OpenTopic>((topic) => navigate({
    ...clearedFilters,
    view: null, topic, status: "all", learning: null, revision: null, related: null,
    node: null, nodeId: null, nodeRevision: null,
  }), [navigate]);
  const refresh = useCallback(() => setVersion((old) => old + 1), []);
  const connection = useResource<Module[]>("/modules", version);
  const me = useResource<Actor | null>("/me", 0, "api");
  const actors = useResource<Actor[]>("/actors", version);
  const topics = useResource<Topic[]>("/topics", version);

  const signedOut = me.status === 401 || connection.status === 401;
  const screenName = screenNameFor(signedOut, unknownView, view);
  useEffect(() => {
    document.title = screenName ? `${screenName} - LoreGraph` : "LoreGraph";
  }, [screenName]);

  let page: ReactNode;
  if (signedOut) {
    page = <BlankState level={1} title="Sign in to LoreGraph" actions={<a className="button-link" href="auth/login">Sign in</a>}>
      Use the work account you were invited with to browse this repository's learnings and review proposed changes.
    </BlankState>;
  } else if (unknownView) {
    page = <BlankState level={1} title="Page not found"
      actions={<button className="primary" onClick={() => navigate({ view: null })}>Go to learnings</button>}>
      This link doesn't match a LoreGraph screen. It may be mistyped or out of date.
    </BlankState>;
  } else if (view === "review" || view === "history") {
    page = <Reviews history={view === "history"} {...{ params, navigate, openRevision, refresh, version }} />;
  } else if (view === "graph") {
    page = <Suspense fallback={<p className="muted">Loading graph...</p>}>
      <GraphView {...{ params, navigate, openGraph, openRevision, openTopic, version, refresh }}
        allowCypher={me.data === null || me.data?.kind === "local"} />
    </Suspense>;
  } else {
    page = <Explorer {...{ params, navigate, openGraph, openRevision, openTopic, version, refresh }}
      modules={connection.data} actors={actors.data ?? []} topics={topics.data ?? []} />;
  }

  return <ActorsContext.Provider value={actors.data ?? []}>
    <header className="masthead">
      <div className="masthead-inner">
        <MastheadLink className="brand" changes={{ view: null }} navigate={navigate}><LogoMark />LoreGraph</MastheadLink>
        <nav aria-label="Main navigation">
          {pages.map(({ value, label }) => <MastheadLink key={value} navigate={navigate} current={!unknownView && view === value} changes={{
            view: value === "explorer" ? null : value,
            item: null, related: null, reviewOffset: null,
            ...(value === "graph" ? { node: null, nodeId: null, nodeRevision: null } : {}),
          }}>{label}</MastheadLink>)}
          {me.data?.kind === "verified_person" && <a className="nav-account" href="auth">Account</a>}
        </nav>
      </div>
    </header>
    <CurrentActorContext.Provider value={me.data ?? null}>
      <div className="page"><ErrorBoundary key={unknownView ? "missing" : view}>{page}</ErrorBoundary></div>
    </CurrentActorContext.Provider>
  </ActorsContext.Provider>;
}

createRoot(document.getElementById("root")!).render(<App />);
