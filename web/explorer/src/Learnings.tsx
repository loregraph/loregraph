import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import {
  graphPath, useLastDefined, useResource, type Actor, type GraphPage, type Learning, type LearningPage, type LearningRef, type Module,
  type Navigate, type OpenGraph, type OpenRevision, type OpenTopic, type Rule, type Topic,
} from "./api";
import { Attribution } from "./Actors";
import { FilterIcon, LogoMark, SearchIcon } from "./Icons";
import { LearningTopics } from "./LearningTopics";
import { PreviewText, Prose } from "./Prose";
import { Badge, Citations, EntityList, RiskBadge, RuleBody, ScopeAssessments, scopeEntities, scopeTagLabels } from "./Rule";
import "./styles/learnings.css";

export const learningFilters = ["q", "file", "module", "risk", "tag", "status", "repository", "creator", "topic", "offset"] as const;

function FilterBar({ params, navigate, modules, actors, topics }: {
  params: URLSearchParams; navigate: Navigate; modules?: Module[]; actors: Actor[]; topics: Topic[];
}) {
  const module = params.get("module");
  const selectedCreator = params.get("creator");
  const moduleOptions = Array.from(new Set([...(modules ?? []).map(({ name }) => name), ...(module ? [module] : [])]));
  const unnamedCreator = selectedCreator && selectedCreator !== "unknown" && !actors.some(({ id }) => id === selectedCreator);
  const [status, setStatus] = useState(params.get("status") ?? "active");
  const searchDisabled = status === "retired" || status === "superseded";
  const activeFilters = learningFilters.filter((field) =>
    field !== "q" && field !== "offset" && (field === "status" ? params.get(field) && params.get(field) !== "active" : params.get(field))
  ).length;
  const [showFilters, setShowFilters] = useState(activeFilters > 0);
  function submit(event: FormEvent<HTMLFormElement>) {
    // Apply filters through the URL so the current learning stays selected.
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const scope = String(form.get("scope") ?? "");
    navigate({
      ...Object.fromEntries(learningFilters.map((field) => [field, String(form.get(field) ?? "").trim() || null])),
      module: scope && scope !== "@repository" ? scope : null,
      repository: scope === "@repository" ? "true" : null,
      offset: null,
    });
  }
  return <form className="filters" aria-label="Filter learnings" onSubmit={submit} onReset={() => {
    setStatus("active");
    navigate(Object.fromEntries(learningFilters.map((field) => [field, null])));
  }}>
    <div className="filter-search">
      <label className="search">
        <SearchIcon />
        <span className="visually-hidden">Search active guidance</span>
        <input name="q" type="search" maxLength={200} placeholder={searchDisabled ? "Search is available for active learnings" : "Search active guidance…"} disabled={searchDisabled} defaultValue={params.get("q") ?? ""} />
      </label>
      <button type="button" className="toggle-button" aria-expanded={showFilters} aria-controls="learning-filters"
        onClick={() => setShowFilters((open) => !open)}>
        <FilterIcon />Filters
        {activeFilters > 0 && <span className="filter-count" aria-label={`${activeFilters} active`}>{activeFilters}</span>}
      </button>
      <button className="primary">Apply filters</button>
    </div>
    <div id="learning-filters" className="filter-options" hidden={!showFilters}>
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
            {Object.entries(scopeTagLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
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
    </div>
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

  return <section className="detail-section related-section" aria-labelledby="related-title">
    <div className="section-heading">
      <h3 id="related-title">Related</h3>
      <button className="text-button" onClick={() => openGraph(focus)}>Open in graph</button>
    </div>
    {!scopedFiles.length && !scopedModules.length && <p className="muted">Repository-wide guidance</p>}
    {!!modules.length && <div className="rule-field">
      <h4>Modules</h4>
      <ul className="scope-links">
        {modules.map((module) => <li key={module}>
          <button className="text-button entity-link" data-kind="module" onClick={() => openGraph({ kind: "module", identifier: module })}>{module}</button>
        </li>)}
      </ul>
    </div>}
    {!!files.length && <div className="rule-field">
      <h4>Files</h4>
      <ul className="scope-links">
        {files.map((file) => <li key={file}>
          <button className="text-button entity-link" data-kind="file" onClick={() => openGraph({ kind: "file", identifier: file })}>{file}</button>
        </li>)}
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
  const loaded = result.data;
  const ready = useMemo(() => loaded && { learning: loaded, pin }, [loaded, pin]);
  // While the next learning loads, keep the previous one and the revision it showed.
  const shown = useLastDefined(ready);
  const pending = !ready && !result.error;
  const [copied, setCopied] = useState<{ identifier: string; message: string }>();
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (loaded && !pin) navigate({ revision: loaded.current_revision }, true);
  }, [loaded, pin, navigate]);
  useEffect(() => {
    if (panel.current && window.matchMedia("(max-width: 700px)").matches) {
      panel.current.scrollIntoView({ block: "start" });
    }
  }, [shown?.learning.id, shown?.pin]);
  if (result.error) return <p className="error" role="alert">{result.error}</p>;
  if (!shown) return <main className="learning-detail" aria-label="Learning detail"><p className="muted">Loading learning…</p></main>;
  const { learning } = shown;
  const revision = learning.revisions.find(({ number }) => number === (shown.pin ? Number(shown.pin) : learning.current_revision));
  if (!revision) return <div className="panel error" role="alert">This revision was not found.{" "}
    <button onClick={() => openRevision({ learning_id: learning.id, revision: learning.current_revision })}>Open current revision</button>
  </div>;
  const learningRef = { learning_id: learning.id, revision: revision.number };
  const older = revision.number !== learning.current_revision;
  const status = older ? "historical" : learning.status === "active" && learning.superseded_by.length ? "superseded" : learning.status;
  const annotations = revision.annotations ?? [];
  const risks = [...new Set(annotations.flatMap(({ risk_level }) => risk_level ? [risk_level] : []))];
  const tags = [...new Set(annotations.flatMap(({ tags }) => tags ?? []))];
  return <main key={learning.id} className="learning-detail" aria-label="Learning detail" ref={panel} tabIndex={0}
    aria-busy={pending} inert={pending}>
    <section className="detail-section guidance-section" aria-labelledby="guidance-title">
      <div className="detail-toolbar">
        <div className="metadata">
          <Badge value={status} />
          {risks.map((risk) => <RiskBadge key={risk} risk={risk} />)}
          {tags.map((tag) => <Badge key={tag} value={tag} />)}
          <span className="id-label" title={learning.id}>ID <span className="source-id">{learning.id.slice(0, 8)}</span></span>
        </div>
        <div className="actions-row">
          <label className="inline-label"><span className="visually-hidden">Revision</span>
            <select value={revision.number} onChange={(event) => {
              openRevision({ ...learningRef, revision: Number(event.target.value) });
              setCopied(undefined);
            }}>
              {[...learning.revisions].reverse().map(({ number }) => <option key={number} value={number}>Revision {number}{number === learning.current_revision ? " · Current" : ""}</option>)}
            </select>
          </label>
          <button className="quiet" onClick={async () => {
            try {
              await navigator.clipboard.writeText(window.location.href);
              setCopied({ identifier: learning.id, message: "Link copied" });
            } catch {
              setCopied({ identifier: learning.id, message: "Copy the link from the address bar." });
            }
          }}>Copy link</button>
          <span aria-live="polite" className="muted">{copied?.identifier === learning.id && copied.message}</span>
        </div>
      </div>
      <h2 id="guidance-title" className="visually-hidden">Guidance</h2>
      <RuleBody rule={revision} showScope={false} />
      {learning.retirement_reason && <div className="rule-field">
        <h4>Retirement reason</h4><Prose text={learning.retirement_reason} />
      </div>}
      <div className="detail-meta">
        <Attribution action="Created" id={learning.created_by} at={learning.created_at} />
        {learning.revisions.length > 1 && <Attribution action="Revision saved" id={revision.created_by} at={revision.created_at} />}
      </div>
    </section>
    <LearningConnections key={revision.id} pin={learningRef} rule={revision} {...{ version, openGraph, openRevision }}
      learningTopics={<LearningTopics learningId={learning.id} assigned={learning.topics ?? []}
        available={topics} {...{ openTopic, refresh }} />} />
    <section className="detail-section" aria-labelledby="evidence-title">
      <div className="section-heading">
        <h3 id="evidence-title">Source evidence</h3>
        <span className="muted">{revision.citations.length} {revision.citations.length === 1 ? "citation" : "citations"}</span>
      </div>
      <Citations citations={revision.citations} />
    </section>
    <div className="detail-footer">
      <button className="text-button" onClick={() => navigate({ view: "review", related: learning.id, item: null, reviewOffset: null })}>Find reviews for this learning</button>
    </div>
  </main>;
}

export function Explorer({ params, navigate, openGraph, openRevision, openTopic, version, modules, actors, topics, refresh }: {
  params: URLSearchParams; navigate: Navigate; openGraph: OpenGraph; openRevision: OpenRevision; openTopic: OpenTopic;
  version: number; modules?: Module[]; actors: Actor[]; topics: Topic[]; refresh: () => void;
}) {
  const query = new URLSearchParams();
  for (const field of learningFilters) {
    const value = params.get(field);
    if (value !== null) query.set(field, value);
  }
  if (["retired", "superseded"].includes(query.get("status") ?? "")) query.delete("q");
  const formKey = learningFilters.filter((field) => field !== "offset").map((field) => params.get(field) ?? "").join("\u001f");
  const result = useResource<LearningPage>("/learnings?" + query, version);
  const page = useLastDefined(result.data);
  const pending = !result.data && !result.error;
  const identifier = params.get("learning");
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const showStatus = query.get("status") === "all";
  const nextOffset = page?.next_offset;
  return <div className="explorer-screen">
    <div className="screen-title"><h1>Learnings</h1></div>
    <FilterBar key={formKey} {...{ params, navigate, modules, actors, topics }} />
    <div className="workspace learning-workspace">
      <aside className="rail learning-rail" aria-label="Matching learnings" tabIndex={0} aria-busy={pending} inert={pending && !!page}>
        {result.error && <p className="error" role="alert">{result.error}</p>}
        {!result.error && !page && <p className="muted">Finding learnings…</p>}
        {!result.error && page && <>
          <div className="rail-heading">
            <h2>Results</h2>
            <span className="muted">{page.items.length > 0 && `${offset + 1}–${offset + page.items.length}`}</span>
          </div>
          {page.items.length === 0 && <p className="empty muted">No learnings match these filters.</p>}
          {page.items.map((item) => <button className="result-card" key={item.id}
            aria-current={identifier === item.id ? "true" : undefined}
            onClick={() => openRevision({ learning_id: item.id, revision: item.revision })}>
            {(showStatus || item.risks.length > 0 || item.tags.length > 0) && <span className="metadata">
              {showStatus && <Badge value={item.status} />}
              {item.risks.map((risk) => <RiskBadge key={risk} risk={risk} />)}
              {item.tags.map((tag) => <Badge key={tag} value={tag} />)}
            </span>}
            <PreviewText text={item.guidance} />
            <EntityList entities={[
              ...scopeEntities(item.modules, item.files, "Repository-wide"),
              ...item.topics.map(({ name }) => ({ kind: "topic" as const, name })),
            ]} />
          </button>)}
          {(offset > 0 || page.next_offset !== null) && <div className="pagination">
            <button disabled={!offset} onClick={() => navigate({ offset: Math.max(0, offset - 25) || null })}>Previous</button>
            {nextOffset != null && <button onClick={() => navigate({ offset: nextOffset })}>Next</button>}
          </div>}
        </>}
      </aside>
      {identifier ? <LearningDetail {...{ identifier, version, openGraph, openRevision, openTopic, navigate, topics, refresh }} pin={params.get("revision")} /> :
        <main className="panel blank-state">
          <LogoMark size={28} />
          <h2>Choose a learning</h2>
          <p>Open a learning to read its guidance and see how it connects to the repository.</p>
        </main>}
    </div>
  </div>;
}
