import { lazy, Suspense, useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  graphPath, useResource, type Actor, type GraphPage, type Learning, type LearningPage, type Module, type Navigate, type OpenGraph, type OpenRevision, type OpenTopic, type LearningRef, type Rule, type ScopeTag, type Topic,
} from "./api";
import { ActorsContext, Attribution } from "./Actors";
import { LearningTopics } from "./LearningTopics";
import { PreviewText, Prose } from "./Prose";
import { Reviews } from "./Reviews";
import { Badge, Citations, RuleBody, ScopeAssessments } from "./Rule";
import "./styles.css";

const GraphView = lazy(() => import("./Graph").then(({ GraphView }) => ({ default: GraphView })));

const filters = ["q", "file", "module", "risk", "tag", "status", "repository", "creator", "topic", "offset"] as const;
const scopeTags = {
  high_volume: "High volume", shared_infrastructure: "Shared infrastructure",
  concurrency_sensitive: "Concurrency sensitive", security_boundary: "Security boundary",
  compatibility_boundary: "Compatibility boundary", generated: "Generated",
} as const satisfies Record<ScopeTag, string>;

function FilterBar({ params, navigate, modules, actors, topics }: {
  params: URLSearchParams; navigate: Navigate; modules?: Module[]; actors: Actor[]; topics: Topic[];
}) {
  const module = params.get("module");
  const selectedCreator = params.get("creator");
  const moduleOptions = Array.from(new Set([...(modules ?? []).map(({ name }) => name), ...(module ? [module] : [])]));
  const unnamedCreator = selectedCreator && selectedCreator !== "unknown" && !actors.some(({ id }) => id === selectedCreator);
  const [status, setStatus] = useState(params.get("status") ?? "active");
  const searchDisabled = status === "retired" || status === "superseded";
  const activeFilters = filters.filter((field) =>
    field !== "q" && field !== "offset" && (field === "status" ? params.get(field) && params.get(field) !== "active" : params.get(field))
  ).length;
  function submit(event: FormEvent<HTMLFormElement>) {
    // Apply filters through the URL so the current learning stays selected.
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const scope = String(form.get("scope") ?? "");
    navigate({
      ...Object.fromEntries(filters.map((field) => [field, String(form.get(field) ?? "").trim() || null])),
      module: scope && scope !== "@repository" ? scope : null,
      repository: scope === "@repository" ? "true" : null,
      offset: null,
    });
  }
  return <form className="panel filters" aria-label="Filter learnings" onSubmit={submit} onReset={() => {
    setStatus("active");
    navigate(Object.fromEntries(filters.map((field) => [field, null])));
  }}>
    <div className="filter-search">
      <label className="search">
        <span className="visually-hidden">Search active guidance</span>
        <input name="q" type="search" maxLength={200} placeholder={searchDisabled ? "Search is available for active learnings" : "Search active guidance…"} disabled={searchDisabled} defaultValue={params.get("q") ?? ""} />
      </label>
      <button className="primary">Apply filters</button>
    </div>
    <details className="filter-options" open={activeFilters > 0}>
    <summary>Filters{activeFilters > 0 && ` (${activeFilters})`}</summary>
    <div className="filter-grid">
      <label>Scope
        <select
          name="scope"
          aria-label="Scope"
          defaultValue={params.has("repository") ? "@repository" : module ?? ""}
        >
          <option value="">Any scope</option>
          <option value="@repository">Repository-wide</option>
          {moduleOptions.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
      </label>
      <label>Exact file<input name="file" placeholder="src/worker.py" maxLength={1024} defaultValue={params.get("file") ?? ""} /></label>
      <label>Risk
        <select name="risk" aria-label="Risk" defaultValue={params.get("risk") ?? ""}>
          <option value="">Any risk</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option>
        </select>
      </label>
      <label>Scope tag
        <select name="tag" aria-label="Scope tag" defaultValue={params.get("tag") ?? ""}>
          <option value="">Any tag</option>
          {Object.entries(scopeTags).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <label>Lifecycle
        <select name="status" aria-label="Lifecycle" value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="active">Active</option><option value="retired">Retired</option><option value="superseded">Superseded</option><option value="all">All states</option>
        </select>
      </label>
      <label>Creator
        <select name="creator" aria-label="Creator" defaultValue={params.get("creator") ?? ""}>
          <option value="">Any creator</option><option value="unknown">Unknown</option>
          {actors.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
          {unnamedCreator && <option value={selectedCreator}>Unknown actor</option>}
        </select>
      </label>
      {topics.length > 0 && <label>Topic
        <select name="topic" defaultValue={params.get("topic") ?? ""}>
          <option value="">Any topic</option>
          {topics.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>}
    </div>
    <button className="quiet clear-filters" type="reset">Clear filters</button>
    </details>
  </form>;
}

function LearningConnections({ pin, rule, version, openGraph, openRevision, learningTopics }: {
  pin: LearningRef; rule: Rule; version: number; openGraph: OpenGraph; openRevision: OpenRevision;
  learningTopics: ReactNode;
}) {
  const focus = { kind: "revision" as const, identifier: pin.learning_id, revision: pin.revision };
  const graph = useResource<GraphPage>(graphPath(focus), version);
  const learningLinks = graph.data?.neighbors.flatMap((connection) =>
    connection.node.ref ? [{ ...connection, target: connection.node.ref }] : [],
  ) ?? [];
  const assessments = rule.annotations ?? [];
  const scopedFiles = rule.scope?.files ?? [];
  const scopedModules = rule.scope?.modules ?? [];
  const files = [...new Set([...scopedFiles, ...assessments.flatMap(({ scope }) => scope.files ?? [])])];
  const modules = [...new Set([...scopedModules, ...assessments.flatMap(({ scope }) => scope.modules ?? [])])];

  return <section className="panel detail-section" aria-labelledby="related-title">
    <div className="section-heading">
      <h3 id="related-title">Related</h3>
      <button className="text-button" onClick={() => openGraph(focus)}>Open in graph</button>
    </div>
    {!scopedFiles.length && !scopedModules.length && <p className="muted">Repository-wide guidance</p>}
    {!!files.length && <div className="rule-field">
      <h4>Files</h4>
      <ul className="scope-links">
        {files.map((file) => <li key={file}><button className="text-button" onClick={() => openGraph({ kind: "file", identifier: file })}><code>{file}</code></button></li>)}
      </ul>
    </div>}
    {!!modules.length && <div className="rule-field">
      <h4>Modules</h4>
      <ul className="scope-links">
        {modules.map((module) => <li key={module}><button className="text-button" onClick={() => openGraph({ kind: "module", identifier: module })}><code>{module}</code></button></li>)}
      </ul>
    </div>}
    {graph.error && <p className="error" role="alert">{graph.error}</p>}
    {!!learningLinks.length && <div className="rule-field">
      <h4>Linked learnings</h4>
      <ul className="scope-links linked-learnings">
        {learningLinks.map(({ node, relation, incoming, target }) => {
          const [from, to] = relation === "EXCEPTION_TO"
            ? ["Has exception", "Exception to"]
            : ["Replaced by", "Replaces"];
          return <li key={`${node.id}/${relation}/${incoming}`}>
            <span className="muted">{incoming ? from : to}</span>
            <button className="text-button" onClick={() => openRevision(target)}>
              <PreviewText text={node.label} />
            </button>
          </li>;
        })}
      </ul>
    </div>}
    {learningTopics}
    <ScopeAssessments annotations={assessments} />
  </section>;
}

function LearningDetail({ identifier, pin, version, openGraph, openRevision, openTopic, navigate, topics, refresh }: {
  identifier: string; pin: string | null; version: number; openGraph: OpenGraph; openRevision: OpenRevision;
  openTopic: OpenTopic; navigate: Navigate; topics: Topic[]; refresh: () => void;
}) {
  const result = useResource<Learning>("/learnings/" + encodeURIComponent(identifier), version);
  const [copying, setCopying] = useState("");
  const panel = useRef<HTMLElement>(null);
  const learning = result.data;
  useEffect(() => {
    if (learning && !pin) navigate({ revision: learning.current_revision }, true);
  }, [learning, pin, navigate]);
  useEffect(() => {
    if (panel.current && window.matchMedia("(max-width: 700px)").matches) {
      panel.current.scrollIntoView({ block: "start" });
    }
  }, [learning?.id, pin]);
  if (result.error) return <p className="error" role="alert">{result.error}</p>;
  if (!learning) return <p className="muted">Loading learning…</p>;
  const revision = learning.revisions.find(({ number }) => number === (pin ? Number(pin) : learning.current_revision));
  if (!revision) return <div className="panel error" role="alert">This revision was not found.{" "}
    <button onClick={() => openRevision({ learning_id: learning.id, revision: learning.current_revision })}>Open current revision</button>
  </div>;
  const learningRef = { learning_id: learning.id, revision: revision.number };
  const older = revision.number !== learning.current_revision;
  const status = older ? "historical" : learning.status === "active" && learning.superseded_by.length ? "superseded" : learning.status;
  return <main className="learning-detail stack" aria-label="Learning detail" ref={panel} tabIndex={0}>
    <section className="panel detail-section guidance-section">
      <div className="section-heading">
        <h2>Guidance</h2>
        <div className="metadata">
          <Badge value={status} /><span className="source-id">{learning.id.slice(0, 8)}</span>
        </div>
      </div>
      <RuleBody rule={revision} showScope={false} />
      {learning.retirement_reason && <div className="rule-field">
        <h4>Retirement reason</h4><Prose text={learning.retirement_reason} />
      </div>}
      <div className="detail-meta">
        <div className="actions-row">
          <label className="inline-label">Revision
            <select value={revision.number} onChange={(event) => {
              openRevision({ ...learningRef, revision: Number(event.target.value) });
              setCopying("");
            }}>
              {[...learning.revisions].reverse().map(({ number }) => <option key={number} value={number}>{number}{number === learning.current_revision ? " · Current" : ""}</option>)}
            </select>
          </label>
          <button className="quiet" onClick={async () => {
            try { await navigator.clipboard.writeText(window.location.href); setCopying("Link copied"); }
            catch { setCopying("Copy the link from the address bar."); }
          }}>Copy link</button>
          <span aria-live="polite" className="muted">{copying}</span>
        </div>
        <div className="metadata">
          <Attribution label="Created by" id={learning.created_by} />
          <Attribution label="Revision saved by" id={revision.created_by} />
        </div>
      </div>
    </section>
    <LearningConnections key={revision.id} pin={learningRef} rule={revision} {...{ version, openGraph, openRevision }}
      learningTopics={<LearningTopics learningId={learning.id} assigned={learning.topics ?? []}
        available={topics} {...{ openTopic, refresh }} />} />
    <section className="panel detail-section">
      <div className="section-heading"><h3>Source evidence</h3><span className="muted">{revision.citations.length} {revision.citations.length === 1 ? "citation" : "citations"}</span></div>
      <Citations citations={revision.citations} />
    </section>
    <button className="quiet related-review" onClick={() => navigate({ view: "review", related: learning.id, item: null, reviewOffset: null })}>Find reviews for this learning</button>
  </main>;
}

function Explorer({ params, navigate, openGraph, openRevision, openTopic, version, modules, actors, topics, refresh }: {
  params: URLSearchParams; navigate: Navigate; openGraph: OpenGraph; openRevision: OpenRevision; openTopic: OpenTopic;
  version: number; modules?: Module[]; actors: Actor[]; topics: Topic[]; refresh: () => void;
}) {
  const query = new URLSearchParams();
  for (const field of filters) {
    const value = params.get(field);
    if (value !== null) query.set(field, value);
  }
  if (["retired", "superseded"].includes(query.get("status") ?? "")) query.delete("q");
  const formKey = filters.filter((field) => field !== "offset").map((field) => params.get(field) ?? "").join("\u001f");
  const result = useResource<LearningPage>("/learnings?" + query, version);
  const identifier = params.get("learning");
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const showStatus = query.get("status") === "all";
  const nextOffset = result.data?.next_offset;
  return <div className="explorer-screen">
    <div className="screen-title"><h1>Learnings</h1></div>
    <FilterBar key={formKey} {...{ params, navigate, modules, actors, topics }} />
    <div className="workspace learning-workspace">
      <aside className="rail learning-rail" aria-label="Matching learnings" tabIndex={0}>
        {result.error && <p className="error" role="alert">{result.error}</p>}
        {!result.error && !result.data && <p className="muted">Finding learnings…</p>}
        {result.data && <>
          <div className="rail-heading">
            <h2>Results</h2>
            <span className="muted">{result.data.items.length > 0 && `${offset + 1}–${offset + result.data.items.length}`}</span>
          </div>
          {result.data.items.length === 0 && <p className="empty muted">No learnings match these filters.</p>}
          {result.data.items.map((item) => <button className="result-card" key={item.id}
            aria-current={identifier === item.id ? "true" : undefined}
            onClick={() => openRevision({ learning_id: item.id, revision: item.revision })}>
            {(showStatus || item.risks.length > 0) && <span className="metadata">
              {showStatus && <Badge value={item.status} />}
              {item.risks.map((risk) => <Badge key={risk} value={risk} />)}
            </span>}
            <PreviewText text={item.guidance} />
            <span className="result-scope">{[...item.modules, ...item.files].join(" · ") || "Repository-wide"}</span>
            {item.topics.length > 0 && <span className="result-topics">{item.topics.map(({ name }) => name).join(" · ")}</span>}
            {item.tags.length > 0 && <div className="metadata">{item.tags.map((tag) => <Badge key={tag} value={tag} />)}</div>}
          </button>)}
          {(offset > 0 || result.data.next_offset !== null) && <div className="pagination">
            <button disabled={!offset} onClick={() => navigate({ offset: Math.max(0, offset - 25) || null })}>Previous</button>
            {nextOffset != null && <button onClick={() => navigate({ offset: nextOffset })}>Next</button>}
          </div>}
        </>}
      </aside>
      {identifier ? <LearningDetail key={identifier} {...{ identifier, version, openGraph, openRevision, openTopic, navigate, topics, refresh }} pin={params.get("revision")} /> :
        <main className="panel blank-state"><h2>Choose a learning</h2><p>Open a learning to read its guidance and see how it connects to the repository.</p></main>}
    </div>
  </div>;
}

function NetworkIcon({ size = 26 }: { size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 26 26" fill="none" aria-hidden="true">
    <path d="M6.8 9.1L12.2 5.9M15.5 7.2L20 17.8M7 12.8L17.8 19.5M5.5 14L5.1 19" stroke="currentColor" strokeWidth="1.5"/>
    <circle cx="14" cy="5" r="2.6" stroke="currentColor" strokeWidth="1.5"/>
    <circle cx="5.8" cy="11.4" r="2.6" stroke="currentColor" strokeWidth="1.5"/>
    <circle cx="5" cy="21" r="2" stroke="currentColor" strokeWidth="1.5"/>
    <circle cx="20.4" cy="20" r="3.1" stroke="currentColor" strokeWidth="1.5"/>
  </svg>;
}

const pages = [
  { value: "explorer", label: "Learnings" },
  { value: "graph", label: "Graph" },
  { value: "review", label: "Review queue" },
  { value: "history", label: "History" },
] as const;

type NavigationChanges = Parameters<Navigate>[0];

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
  const view = pages.find(({ value }) => value === params.get("view"))?.value ?? "explorer";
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
    ...Object.fromEntries(filters.map((field) => [field, null])),
    view: null, topic, status: "all", learning: null, revision: null, related: null,
    node: null, nodeId: null, nodeRevision: null,
  }), [navigate]);
  const refresh = useCallback(() => setVersion((old) => old + 1), []);
  const connection = useResource<Module[]>("/modules", version);
  const me = useResource<Actor | null>("/me", 0, "api");
  const actors = useResource<Actor[]>("/actors", version);
  const topics = useResource<Topic[]>("/topics", version);

  let page: ReactNode;
  if (me.status === 401 || connection.status === 401) {
    page = <main className="panel blank-state">
      <h1>Sign in to LoreGraph</h1><a className="button-link" href="auth">Sign in</a>
    </main>;
  } else if (view === "review" || view === "history") {
    page = <Reviews history={view === "history"} {...{ params, navigate, openRevision, refresh, version }} />;
  } else if (view === "graph") {
    page = <Suspense fallback={<p className="muted">Loading graph...</p>}>
      <GraphView {...{ params, navigate, openGraph, openRevision, openTopic, version }}
        allowCypher={me.data === null || me.data?.kind === "local"} />
    </Suspense>;
  } else {
    page = <Explorer {...{ params, navigate, openGraph, openRevision, openTopic, version, refresh }}
      modules={connection.data} actors={actors.data ?? []} topics={topics.data ?? []} />;
  }

  return <ActorsContext.Provider value={actors.data ?? []}>
    <header className="masthead">
      <div className="masthead-inner">
        <MastheadLink className="brand" changes={{ view: null }} navigate={navigate}><NetworkIcon />LoreGraph</MastheadLink>
        <nav aria-label="Main navigation">
          {pages.map(({ value, label }) => <MastheadLink key={value} navigate={navigate} current={view === value} changes={{
            view: value === "explorer" ? null : value,
            item: null, related: null, reviewOffset: null,
            ...(value === "graph" ? { node: null, nodeId: null, nodeRevision: null } : {}),
          }}>{label}</MastheadLink>)}
          {me.data?.kind === "verified_person" && <a href="auth">Account</a>}
        </nav>
      </div>
    </header>
    <div className="page">{page}</div>
  </ActorsContext.Provider>;
}

createRoot(document.getElementById("root")!).render(<App />);
