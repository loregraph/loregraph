import { useState, type FormEvent } from "react";
import {
  api, ApiError, humanize, useResource, type Candidate, type Consolidation, type Decision, type Evidence,
  type HistoryOutcome, type HistoryPage, type Navigate, type OpenRevision, type Proposal, type LearningRef, type Reference, type ReviewKind,
  type ReviewPage, type ReviewStatus, type Rule, type ReviewRequest, type ProposalEdit, type ConsolidationEdit,
} from "./api";
import { Attribution } from "./Actors";
import { PreviewText, Prose } from "./Prose";
import { Badge, Citations, EvidenceCard, RevisionLink, RuleBody } from "./Rule";

const outcomes = {
  automatic_keep: { value: "automatic_keep", label: "Kept automatically" },
  accepted: { value: "accepted", label: "Accepted" },
  dismissed: { value: "dismissed", label: "Dismissed" },
} as const satisfies { [Outcome in HistoryOutcome]: { value: Outcome; label: string } };
const resultHeadings = {
  accepted: "Accepted result",
  dismissed: "Dismissed proposal",
  pending: "Proposed result",
} as const satisfies Record<ReviewStatus, string>;

const revisionKey = (revision: LearningRef) => `${revision.learning_id}@${revision.revision}`;

function compare(decision: Decision): [string, string, string] {
  switch (decision.action) {
    case "merge": return ["Receives the merged wording", "Merges into A", "The new revision of A combines both rules and their evidence. It replaces B in recall."];
    case "supersede": return ["Replacement rule", "Rule to replace", "The new revision of A replaces B in recall."];
    case "exception": return ["Exception", "Base rule", "A takes precedence in its narrower scope. B applies elsewhere."];
    case "retire": return ["Proposed for retirement", decision.retire_targets.length === 2 ? "Proposed for retirement" : "Stays in recall",
      decision.retire_targets.length === 2 ? "Remove A and B from recall and keep their histories." : "Remove A from recall and keep its history. B stays in recall."];
    case "conflict": return ["Conflicting rule", "Conflicting rule", "Keep both rules and flag the unresolved disagreement in recall."];
    default: return ["Keep separately", "Keep separately", "Keep A and B as separate rules in recall."];
  }
}

function Comparison({ item, openRevision }: { item: Consolidation; openRevision: OpenRevision }) {
  const decision = item.decision;
  if (!decision || item.sources?.length !== 2) return <p className="muted">No comparison is available yet.</p>;
  const target = decision.retire_targets?.[0] ?? decision.target;
  const candidates = target && revisionKey(item.sources[1].target) === revisionKey(target) ? [...item.sources].reverse() : item.sources;
  const [roleA, roleB, effect] = compare(decision);
  const fallbackHeading = decision.action === "keep" ? "Recorded result" : resultHeadings.pending;
  const heading = item.review_status ? resultHeadings[item.review_status] : fallbackHeading;
  return <>
    <div className="comparison">
      {candidates.map(({ target, content }: Candidate, index) => <section className="panel candidate" key={revisionKey(target)}>
        <div className="section-heading"><h3>Candidate {index === 0 ? "A" : "B"}</h3></div>
        <p className="candidate-role">{index === 0 ? roleA : roleB}</p>
        <RevisionLink target={target} openRevision={openRevision} />
        <RuleBody rule={content} />
        <details><summary>Candidate evidence ({content.citations.length})</summary><Citations citations={content.citations} /></details>
      </section>)}
    </div>
    <section className="panel result-panel">
      <h3>{heading}</h3>
      {decision.content && <RuleBody rule={decision.content} />}
      <p className="effect">{effect}</p>
      <div className="rule-field"><h4>Reason</h4><Prose text={decision.reason} /></div>
      <ReferenceCards references={decision.citations} sources={candidates.flatMap(({ content }) => content.citations.map(({ evidence }) => evidence))} />
      {item.review_reason && <div className="rule-field"><h4>Reviewer note</h4><Prose text={item.review_reason} /></div>}
    </section>
  </>;
}

function ReferenceCards({ references, sources }: { references: Reference[]; sources: Evidence[] }) {
  return <>{references.map(({ stance, quote, source_id }, index) => <EvidenceCard
    key={`${source_id}/${index}`} {...{ stance, quote }} label={source_id}
    evidence={sources.find((source) => source.source_id === source_id)}
  />)}</>;
}

function ProposalView({ item, openRevision }: { item: Proposal; openRevision: OpenRevision }) {
  return <>
    {item.target_content && <section className="panel">
      <h3>Current rule at proposal time</h3>
      {item.content.target && <RevisionLink target={item.content.target} openRevision={openRevision} />}
      <RuleBody rule={item.target_content} />
      <details><summary>Current rule evidence</summary><Citations citations={item.target_content.citations} /></details>
    </section>}
    <section className="panel result-panel">
      <h3>{resultHeadings[item.status]}</h3>
      <RuleBody rule={item.content} />
      <EvidenceCard evidence={item.evidence} stance={item.content.evidence_stance} quote={item.content.quote} />
      <ReferenceCards references={item.content.citations} sources={[item.evidence, ...(item.related_evidence ?? [])]} />
      {item.review_reason && <div className="rule-field"><h4>Reviewer note</h4><Prose text={item.review_reason} /></div>}
    </section>
  </>;
}

const editableFields = [
  { name: "guidance", label: "Guidance" },
  { name: "rationale", label: "Why" },
  { name: "applicability", label: "Applies when" },
  { name: "limitation", label: "Limits" },
] as const satisfies readonly { name: keyof Rule; label: string }[];
type EditFields = Pick<Rule, (typeof editableFields)[number]["name"]>;
type Edit = ProposalEdit | ConsolidationEdit;

function Actions({ endpoint, version, rule, patch, onUpdate }: {
  endpoint: string; version: number; rule: Rule | null; patch: (fields: EditFields, expected_version: number) => Edit; onUpdate: () => void;
}) {
  const [reason, setReason] = useState("");
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState<"save" | "accept" | "dismiss" | null>(null);
  const [error, setError] = useState("");
  const [stale, setStale] = useState(false);

  async function submit(action: NonNullable<typeof busy>, path: string, method: "POST" | "PUT", payload: ReviewRequest | Edit) {
    if (busy || stale) return;
    setBusy(action);
    setError("");
    try {
      await api(path, undefined, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      setEditing(false);
      setReason("");
      onUpdate();
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
      setStale(error instanceof ApiError && error.status === 409);
    } finally {
      setBusy(null);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    // Submit the pinned draft in place so a stale version can be reported here.
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const guidance = String(form.get("guidance") ?? "").trim();
    const optional = (field: keyof EditFields) => String(form.get(field) ?? "").trim() || null;
    await submit("save", endpoint, "PUT", patch({
      guidance, rationale: optional("rationale"),
      applicability: optional("applicability"), limitation: optional("limitation"),
    }, version));
  }

  function decide(accept: boolean) {
    return submit(accept ? "accept" : "dismiss", endpoint + "/decision?accept=" + accept, "POST", {
      expected_version: version,
      reason: reason.trim() || (accept ? "Reviewed in the learning explorer." : "Dismissed in the learning explorer."),
    });
  }

  return <section className="panel actions">
    <div className="section-heading"><h3>Review decision</h3><span className="source-id">Version {version}</span></div>
    {error && <div className="error" role="alert">
      <p>{error}</p>
      {stale && <button onClick={() => { setStale(false); setEditing(false); setError(""); onUpdate(); }}>Reload review</button>}
    </div>}
    {editing && rule ? <form className="editor" onSubmit={save}>
      {editableFields.map(({ name, label }) => <label key={name}>{label}
        <textarea name={name} aria-label={label} rows={2} defaultValue={rule[name] ?? ""} required={name === "guidance"} readOnly={busy !== null} />
      </label>)}
      <div className="actions-row">
        <button className="primary" disabled={stale} aria-disabled={busy === "save"} aria-busy={busy === "save"}>{busy === "save" ? "Saving..." : "Save draft"}</button>
        <button type="button" disabled={busy !== null} onClick={() => setEditing(false)}>Cancel</button>
      </div>
    </form> : <div className="editor">
      <label>Review note <textarea rows={2} value={reason} readOnly={busy !== null} onChange={(event) => setReason(event.target.value)} placeholder="Optional reason for this decision" /></label>
      <div className="actions-row">
        <button className="primary" disabled={stale || busy === "dismiss"} aria-disabled={busy === "accept"} aria-busy={busy === "accept"} onClick={() => decide(true)}>{busy === "accept" ? "Accepting..." : "Accept"}</button>
        <button disabled={stale || busy === "accept"} aria-disabled={busy === "dismiss"} aria-busy={busy === "dismiss"} onClick={() => decide(false)}>{busy === "dismiss" ? "Dismissing..." : "Dismiss"}</button>
        {rule && <button className="quiet" disabled={busy !== null || stale} onClick={() => setEditing(true)}>Edit wording</button>}
      </div>
    </div>}
  </section>;
}

function ReviewDetail({ id, kind, openRevision, refresh, version, navigate }: {
  id: string; kind: ReviewKind; version: number; refresh: () => void; openRevision: OpenRevision; navigate: Navigate;
}) {
  const endpoint = `/${kind === "proposal" ? "proposals" : "consolidations"}/${encodeURIComponent(id)}`;
  const proposals = useResource<Proposal>(kind === "proposal" ? endpoint : null, version);
  const consolidations = useResource<Consolidation>(kind === "consolidation" ? endpoint : null, version);
  const err = proposals.error ?? consolidations.error;
  const proposal = proposals.data;
  const consolidation = consolidations.data;
  const decision = consolidation?.decision;
  const resultingLearning = consolidation?.review_status === "accepted" ? decision?.target?.learning_id : null;
  if (err) return <p className="error" role="alert">{err}</p>;
  if (!proposal && !consolidation) return <p className="muted">Loading review…</p>;

  return <main className="detail stack">
    {proposal && <>
      <div className="detail-heading">
        <Badge value={proposal.status} />
        <h2>{humanize(proposal.content.action)} learning</h2>
        <div className="metadata">
          <Attribution label="Submitted by" id={proposal.submitted_by} />
          <Attribution label="Proposed by" id={proposal.proposed_by} />
          <Attribution label="Edited by" id={proposal.edited_by} />
          <Attribution label="Reviewed by" id={proposal.reviewed_by} />
        </div>
        {proposal.learning_id && <button className="text-button" onClick={() => navigate({ view: null, item: null, learning: proposal.learning_id ?? null, revision: null })}>Open resulting learning</button>}
      </div>
      <ProposalView item={proposal} openRevision={openRevision} />
      {proposal.status === "pending" && <Actions {...{ endpoint }} version={proposal.version}
        rule={proposal.content.action === "reinforce" ? null : proposal.content}
        patch={(fields, expected_version) => ({ expected_version, content: { ...proposal.content, ...fields } })} onUpdate={refresh} />}
    </>}
    {consolidation && <>
      <div className="detail-heading">
        <div className="metadata"><Badge value={consolidation.review_status ?? consolidation.status} /><span className="muted">Prompt version {consolidation.prompt_version}</span></div>
        <h2>{humanize(consolidation.decision?.action ?? "consolidation")}</h2>
        <div className="metadata">
          <Attribution label="Proposed by" id={consolidation.proposed_by} />
          <Attribution label="Edited by" id={consolidation.edited_by} />
          <Attribution label="Reviewed by" id={consolidation.reviewed_by} />
        </div>
        {resultingLearning && <button className="text-button"
          onClick={() => navigate({ view: null, item: null, learning: resultingLearning, revision: null })}>Open resulting learning</button>}
      </div>
      <Comparison item={consolidation} openRevision={openRevision} />
      {consolidation.review_status === "pending" && decision && <Actions {...{ endpoint }} version={consolidation.version}
        rule={decision.content ?? null} patch={(fields, expected_version) => ({ expected_version, decision: { ...decision, content: decision.content ? { ...decision.content, ...fields } : null } })}
        onUpdate={refresh} />}
    </>}
  </main>;
}

export function Reviews({ history, params, navigate, openRevision, refresh, version }: {
  history: boolean; params: URLSearchParams; navigate: Navigate; openRevision: OpenRevision; refresh: () => void; version: number;
}) {
  const related = params.get("related");
  const offset = Math.max(0, Number(params.get("reviewOffset")) || 0);
  const reviewQuery = new URLSearchParams({ offset: String(offset) });
  if (related) reviewQuery.set("learning_id", related);
  const outcome = Object.values(outcomes).find(({ value }) => value === params.get("outcome")) ?? outcomes.automatic_keep;
  const historyOffset = Math.max(0, Number(params.get("historyOffset")) || 0);
  const historyQuery = new URLSearchParams({ outcome: outcome.value, offset: String(historyOffset) });
  const pending = useResource<ReviewPage>(history ? null : "/reviews?" + reviewQuery, version);
  const past = useResource<HistoryPage>(history ? "/history?" + historyQuery : null, version);
  const previousHistory = past.data?.previous_offset;
  const nextHistory = past.data?.next_offset;
  const nextReview = pending.data?.next_offset;
  const selected = params.get("item");
  const kind = params.get("kind") === "proposal" ? "proposal" : "consolidation";
  const error = pending.error ?? past.error;
  return <>
    <div className="screen-title">
      <h1>{history ? "Consolidation history" : "Review queue"}</h1>
      <div className="actions-row">
        {related && !history && <button className="quiet" onClick={() => navigate({ related: null, item: null, reviewOffset: null })}>Show all reviews</button>}
        <button onClick={refresh}>Refresh</button>
      </div>
    </div>
    {history && <div className="segmented" aria-label="Decision outcome">
      {Object.values(outcomes).map(({ value, label }) => <button key={value} aria-pressed={outcome.value === value}
        onClick={() => navigate({ outcome: value, item: null, historyOffset: null })}>{label}</button>)}
    </div>}
    <div className="workspace">
      <aside className="rail" aria-label={history ? "Consolidation decisions" : "Pending reviews"}>
        {error && <p className="error" role="alert">{error}</p>}
        {!pending.data && !past.data && !error && <p className="muted">Loading reviews…</p>}
        {pending.data?.items.length === 0 && <p className="muted empty">{related ? "No reviews waiting for this learning." : "No reviews waiting for a decision."}</p>}
        {past.data?.pairs.length === 0 && <p className="muted empty">No decisions for this outcome.</p>}
        {pending.data?.items.map((row) => <button className="result-card" key={row.id} aria-current={selected === row.id ? "true" : undefined}
          onClick={() => navigate({ item: row.id, kind: row.kind })}>
          <span className="metadata"><Badge value={row.action} /><span className="muted">{row.kind}</span></span>
          <PreviewText text={row.guidance} />
        </button>)}
        {pending.data && (offset > 0 || pending.data.next_offset !== null) && <div className="pagination">
          <button disabled={!offset} onClick={() => navigate({ reviewOffset: Math.max(0, offset - 25) || null, item: null })}>Previous</button>
          {nextReview != null && <button onClick={() => navigate({ reviewOffset: nextReview, item: null })}>Next</button>}
        </div>}
        {past.data?.pairs.map(({ latest, earlier }) => <div className="history-card" key={latest.id}>
          <button className="result-card" aria-current={selected === latest.id ? "true" : undefined}
            onClick={() => navigate({ item: latest.id, kind: "consolidation" })}>
            <PreviewText text={latest.rules[0]} /><PreviewText text={latest.rules[1]} />
            <span className="muted">{new Date(latest.updated_at).toLocaleDateString()}</span>
          </button>
          {earlier.length > 0 && <details><summary>{earlier.length} earlier {earlier.length === 1 ? "comparison" : "comparisons"}</summary>
            {earlier.map((row) => <button className="text-button" aria-current={selected === row.id ? "true" : undefined} key={row.id}
              onClick={() => navigate({ item: row.id, kind: "consolidation" })}>
              {row.inputs.map((input) => `v${input.revision}`).join(" · ")} · {new Date(row.updated_at).toLocaleString()}
            </button>)}
          </details>}
        </div>)}
        {(nextHistory != null || previousHistory != null) && <div className="pagination">
          {previousHistory != null && <button onClick={() => navigate({ historyOffset: previousHistory || null, item: null })}>Previous</button>}
          {nextHistory != null && <button onClick={() => navigate({ historyOffset: nextHistory, item: null })}>Next</button>}
        </div>}
      </aside>
      {selected ? <ReviewDetail key={`${kind}/${selected}`} id={selected} {...{ kind, openRevision, version, refresh, navigate }} /> :
        <main className="panel blank-state"><h2>{history ? "Choose a comparison" : "Choose a review"}</h2></main>}
    </div>
  </>;
}
