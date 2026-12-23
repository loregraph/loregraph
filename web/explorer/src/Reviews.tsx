import { useContext, useMemo, useState, type FormEvent } from "react";
import {
  api, ApiError, isMissing, pluralize, sentenceCase, useLastDefined, useResource, type Candidate, type ConsolidationAction, type Consolidation, type Decision, type Evidence,
  type HistoryOutcome, type HistoryPage, type Navigate, type OpenRevision, type Proposal, type LearningRef, type Reference, type ReviewKind,
  type ReviewPage, type ReviewStatus, type Rule, type ReviewRequest, type ProposalEdit, type ConsolidationEdit,
} from "./api";
import { Attribution, CurrentActorContext } from "./Actors";
import { PreviewText, Prose } from "./Prose";
import { Badge, Citations, EvidenceCard, RevisionLink, RuleBody } from "./Rule";
import { BlankState, ErrorNotice } from "./States";
import { Time } from "./Time";
import "./styles/reviews.css";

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

const acceptedConsolidations = {
  merge: ["Merge accepted", "Rule A now has a new revision that combines both rules and their evidence. Rule B no longer appears in recall."],
  supersede: ["Replacement accepted", "Rule A's new revision now appears in recall in place of rule B."],
  exception: ["Exception accepted", "Rule A applies in its narrower scope. Rule B still applies everywhere else."],
  retire: ["Retirement accepted", "The retired rules no longer appear in recall. Their history is kept."],
  conflict: ["Conflict flagged", "Both rules stay in recall, and recall now shows that they disagree."],
  keep: ["Decision recorded", "Both rules stay as they are."],
} as const satisfies Record<ConsolidationAction, readonly [string, string]>;
const acceptedProposals = {
  create: "The new learning now appears in recall.",
  reinforce: "The learning now cites this evidence.",
  revise: "The learning has a new revision with this wording.",
} as const satisfies Record<Proposal["content"]["action"], string>;

const revisionKey = (revision: LearningRef) => `${revision.learning_id}@${revision.revision}`;

function blankState(history: boolean, empty: boolean): [string, string] {
  if (history) {
    return empty
      ? ["No decisions yet", "Decisions with this outcome appear here once a consolidation is reviewed or kept."]
      : ["Choose a comparison", "Open a decision to see both rules, the result and the reasoning behind it."];
  }
  return empty
    ? ["The queue is clear", "Workers add proposals and consolidations here. Refresh to load their latest work."]
    : ["Choose a review", "Open a review to compare the rules, check their evidence and decide."];
}

function compare(decision: Decision, accepted: boolean): [string, string, string] {
  switch (decision.action) {
    case "merge": return ["Receives the merged wording", "Merges into A", "The new revision of A combines both rules and their evidence. It replaces B in recall."];
    case "supersede": return ["Replacement rule", "Rule to replace", "The new revision of A replaces B in recall."];
    case "exception": return ["Exception", "Base rule", "A takes precedence in its narrower scope. B applies elsewhere."];
    case "retire": {
      const both = decision.retire_targets.length === 2;
      if (accepted) return ["Retired", both ? "Retired" : "Kept in recall",
        both ? "A and B left recall. Both histories are preserved." : "A left recall. Its history is preserved. B stayed in recall."];
      return ["Proposed for retirement", both ? "Proposed for retirement" : "Stays in recall",
        both ? "Remove A and B from recall and keep their histories." : "Remove A from recall and keep its history. B stays in recall."];
    }
    case "conflict": return ["Conflicting rule", "Conflicting rule", "Keep both rules and flag the unresolved disagreement in recall."];
    default: return ["Keep separately", "Keep separately", "Keep A and B as separate rules in recall."];
  }
}

function orderedCandidates(item: Consolidation) {
  const candidates = item.sources ?? [];
  const target = item.decision?.retire_targets[0] ?? item.decision?.target;
  return target && candidates.length === 2 && revisionKey(candidates[1].target) === revisionKey(target)
    ? [...candidates].reverse() : candidates;
}

function Comparison({ item, openRevision }: { item: Consolidation; openRevision: OpenRevision }) {
  const decision = item.decision;
  const candidates = orderedCandidates(item);
  if (!decision || candidates.length !== 2) return <p className="muted">No comparison is available yet.</p>;
  const [roleA, roleB, effect] = compare(decision, item.review_status === "accepted");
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

function Actions({ endpoint, version, rule, patch, comparison, editableAudience, onUpdate, onDecided }: {
  endpoint: string; version: number; rule: Rule | null; patch: (fields: EditFields, expected_version: number) => Edit;
  comparison?: Consolidation;
  editableAudience?: Proposal["content"]["audience"];
  onUpdate: () => void; onDecided: (accept: boolean) => void;
}) {
  const [reason, setReason] = useState("");
  const [retirementReason, setRetirementReason] = useState("");
  const [editing, setEditing] = useState<"wording" | "retirement" | null>(null);
  const retiresBoth = comparison?.decision?.retire_targets.length === 2;
  const acceptLabel = retiresBoth ? "Accept retirement of both" : "Accept";
  const [busy, setBusy] = useState<"save" | "accept" | "dismiss" | null>(null);
  const [error, setError] = useState("");
  const [stale, setStale] = useState(false);

  async function submit(action: NonNullable<typeof busy>, path: string, method: "POST" | "PUT", payload: ReviewRequest | Edit) {
    if (busy || stale) return;
    setBusy(action);
    setError("");
    try {
      await api(path, undefined, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      setEditing(null);
      setReason("");
      if (action !== "save") onDecided(action === "accept");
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
    if (editing === "retirement" && comparison) {
      const targets = orderedCandidates(comparison).map(({ target }) => target);
      return submit("save", endpoint, "PUT", {
        expected_version: version,
        decision: { action: "retire", retire_targets: targets, reason: retirementReason.trim(), citations: [] },
      });
    }
    const form = new FormData(event.currentTarget);
    const guidance = String(form.get("guidance") ?? "").trim();
    const optional = (field: keyof EditFields) => String(form.get(field) ?? "").trim() || null;
    const edit = patch({
      guidance, rationale: optional("rationale"),
      applicability: optional("applicability"), limitation: optional("limitation"),
    }, version);
    if (editableAudience && "content" in edit) {
      edit.content.audience = form.get("audience") === "personal" ? "personal" : "shared";
    }
    await submit("save", endpoint, "PUT", edit);
  }

  function decide(accept: boolean) {
    return submit(accept ? "accept" : "dismiss", endpoint + "/decision?accept=" + accept, "POST", {
      expected_version: version,
      reason: reason.trim() || (accept ? "Reviewed in the learning explorer." : "Dismissed in the learning explorer."),
    });
  }

  return <section className="panel actions">
    <h3>Review decision</h3>
    {error && <ErrorNotice message={error} retryLabel="Reload review"
      onRetry={stale ? () => { setStale(false); setEditing(null); setError(""); onUpdate(); } : undefined} />}
    {editing ? <form className="editor" onSubmit={save}>
      {editableAudience && <label>Audience
        <select name="audience" aria-label="Audience" aria-describedby="audience-help" defaultValue={editableAudience} disabled={busy !== null}>
          <option value="shared">Shared guidance</option>
          <option value="personal">My preference</option>
        </select>
        <span id="audience-help" className="muted">Teammates can read personal preferences. Only you can edit them.</span>
      </label>}
      {editing === "retirement" ? <>
        <p>Replace the proposal with a draft to retire A and B. Both stay in recall until you accept the draft. Their evidence and history will be kept.</p>
        <label>Why retire both?
          <textarea rows={2} value={retirementReason} onChange={(event) => setRetirementReason(event.target.value)} readOnly={busy !== null} required autoFocus />
        </label>
      </> : rule && editableFields.map(({ name, label }) => <label key={name}>{label}
        <textarea name={name} aria-label={label} rows={2} defaultValue={rule[name] ?? ""} required={name === "guidance"} readOnly={busy !== null} />
      </label>)}
      <div className="actions-row">
        <button className="primary" disabled={stale || (editing === "retirement" && !retirementReason.trim())} aria-disabled={busy === "save"} aria-busy={busy === "save"}>{busy === "save" ? "Saving..." : "Save draft"}</button>
        <button type="button" disabled={busy !== null} onClick={() => setEditing(null)}>Cancel</button>
      </div>
    </form> : <div className="editor">
      <label>Review note <textarea rows={2} value={reason} readOnly={busy !== null} onChange={(event) => setReason(event.target.value)} placeholder="Optional reason for this decision" /></label>
      <div className="actions-row">
        <button className="primary" disabled={stale || busy === "dismiss"} aria-disabled={busy === "accept"} aria-busy={busy === "accept"} onClick={() => decide(true)}>{busy === "accept" ? "Accepting..." : acceptLabel}</button>
        <button disabled={stale || busy === "accept"} aria-disabled={busy === "dismiss"} aria-busy={busy === "dismiss"} onClick={() => decide(false)}>{busy === "dismiss" ? "Dismissing..." : "Dismiss"}</button>
        {rule && <button className="quiet" disabled={busy !== null || stale} onClick={() => setEditing("wording")}>{editableAudience ? "Edit proposal" : "Edit wording"}</button>}
        {comparison?.sources?.length === 2 && !retiresBoth && <button className="quiet retire-both" disabled={busy !== null || stale}
          onClick={() => { setRetirementReason(reason); setEditing("retirement"); }}>Retire both</button>}
      </div>
    </div>}
  </section>;
}

type Shown =
  | { kind: "proposal"; item: Proposal }
  | { kind: "consolidation"; item: Consolidation };

const endpointFor = (kind: ReviewKind, id: string) => `/${kind === "proposal" ? "proposals" : "consolidations"}/${encodeURIComponent(id)}`;

function DecisionNote({ title, text, learningId, navigate }: { title: string; text: string; learningId?: string | null; navigate: Navigate }) {
  return <section className="panel decision-note" role="status">
    <h3>{title}</h3>
    <p>{text}</p>
    {learningId && <button className="text-button" onClick={() => navigate({ view: null, item: null, learning: learningId, revision: null })}>Open resulting learning</button>}
  </section>;
}

/** The learning a decided review produced, if any. */
function resultingLearningOf(shown: Shown) {
  if (shown.kind === "proposal") return shown.item.learning_id;
  return shown.item.review_status === "accepted" ? shown.item.decision?.target?.learning_id : null;
}

function decisionNote(shown: Shown, accepted: boolean): [string, string] {
  if (shown.kind === "proposal") {
    return accepted ? ["Proposal accepted", acceptedProposals[shown.item.content.action]] : ["Proposal dismissed", "Nothing was saved to recall."];
  }
  const action = shown.item.decision?.action;
  if (!accepted || !action) return ["Proposal dismissed", "Nothing changed. Both rules stay as they were."];
  return [...acceptedConsolidations[action]];
}

function ReviewDetail({ id, kind, history, openRevision, refresh, version, navigate }: {
  id: string; kind: ReviewKind; history: boolean; version: number; refresh: () => void; openRevision: OpenRevision; navigate: Navigate;
}) {
  const endpoint = endpointFor(kind, id);
  const me = useContext(CurrentActorContext);
  const proposals = useResource<Proposal>(kind === "proposal" ? endpoint : null, version);
  const consolidations = useResource<Consolidation>(kind === "consolidation" ? endpoint : null, version);
  const ready = useMemo<Shown | undefined>(() => {
    if (proposals.data) return { kind: "proposal", item: proposals.data };
    if (consolidations.data) return { kind: "consolidation", item: consolidations.data };
    return undefined;
  }, [proposals.data, consolidations.data]);
  // Keep the previous review on screen, inert, until the next one arrives.
  const shown = useLastDefined(ready);
  const [decided, setDecided] = useState<{ id: string; accepted: boolean } | null>(null);
  const err = proposals.error ?? consolidations.error;
  if (isMissing(proposals.status ?? consolidations.status)) return <BlankState title={history ? "Decision not found" : "Review not found"}
    actions={<button onClick={() => navigate({ item: null })}>Close</button>}>
    This link may be out of date, or the item was removed after a newer comparison replaced it.
  </BlankState>;
  if (err) return <BlankState problem title="Couldn't load this review"
    actions={<button onClick={refresh}>Try again</button>}>{err}</BlankState>;
  if (!shown) return <p className="muted">Loading review...</p>;

  const pending = !ready;
  const audience = shown.kind === "proposal" ? shown.item.content.audience : shown.item.sources?.[0]?.audience;
  const owner = shown.kind === "proposal" ? shown.item.submitted_by : shown.item.sources?.[0]?.created_by;
  const mine = !!me && me.id === owner;
  const readOnly = audience === "personal" && !mine;
  const itemEndpoint = endpointFor(shown.kind, shown.item.id);
  const status = shown.kind === "proposal" ? shown.item.status : shown.item.review_status;
  const outdated = shown.kind === "consolidation" && status === "pending" && shown.item.inputs_current === false;
  const decision = shown.kind === "consolidation" ? shown.item.decision : null;
  const resultingLearning = resultingLearningOf(shown);
  const note = decided?.id === shown.item.id && status !== "pending" ? decisionNote(shown, decided.accepted) : null;
  const onDecided = (accepted: boolean) => setDecided({ id: shown.item.id, accepted });
  const openResult = resultingLearning && !note && <button className="text-button"
    onClick={() => navigate({ view: null, item: null, learning: resultingLearning, revision: null })}>Open resulting learning</button>;
  const reviewedAt = (reviewer?: string | null) => reviewer ? shown.item.updated_at : null;

  return <main key={shown.item.id} className="detail stack" aria-busy={pending} inert={pending}>
    {shown.kind === "proposal" && <>
      <div className="detail-heading">
        <Badge value={shown.item.status} />
        <Badge value={shown.item.content.audience} />
        <h2>{sentenceCase(shown.item.content.action)} learning</h2>
        <div className="metadata">
          <Attribution action="Submitted" id={shown.item.submitted_by} at={shown.item.created_at} />
          <Attribution action="Proposed" id={shown.item.proposed_by} />
          <Attribution action="Edited" id={shown.item.edited_by} />
          <Attribution action="Reviewed" id={shown.item.reviewed_by} at={reviewedAt(shown.item.reviewed_by)} />
        </div>
        {openResult}
      </div>
      <ProposalView item={shown.item} openRevision={openRevision} />
      {shown.item.status === "pending" && !readOnly && <Actions endpoint={itemEndpoint} version={shown.item.version}
        editableAudience={mine && shown.item.content.action === "create" ? shown.item.content.audience : undefined}
        rule={shown.item.content.action === "reinforce" ? null : shown.item.content}
        patch={(fields, expected_version) => ({ expected_version, content: { ...shown.item.content, ...fields } })}
        onUpdate={refresh} onDecided={onDecided} />}
    </>}
    {shown.kind === "consolidation" && <>
      <div className="detail-heading">
        <Badge value={outdated ? "outdated" : shown.item.review_status ?? shown.item.status} />
        {audience && <Badge value={audience} />}
        <h2>{sentenceCase(decision?.action ?? "consolidation")}</h2>
        <div className="metadata">
          {audience === "personal" && <Attribution action="Created" id={owner} />}
          <span title={`Prompt version ${shown.item.prompt_version}`}>
            <Attribution action="Proposed" id={shown.item.proposed_by} at={shown.item.created_at} />
          </span>
          <Attribution action="Edited" id={shown.item.edited_by} />
          <Attribution action="Reviewed" id={shown.item.reviewed_by} at={reviewedAt(shown.item.reviewed_by)} />
        </div>
        {openResult}
      </div>
      {outdated && <p className="panel" role="status">A rule changed, was retired, or was replaced. This comparison has left the review queue.</p>}
      <Comparison item={shown.item} openRevision={openRevision} />
      {shown.item.review_status === "pending" && !readOnly && !outdated && decision && <Actions key={shown.item.version} endpoint={itemEndpoint} version={shown.item.version} comparison={shown.item}
        rule={decision.content ?? null}
        patch={(fields, expected_version) => ({ expected_version, decision: { ...decision, content: decision.content ? { ...decision.content, ...fields } : null } })}
        onUpdate={refresh} onDecided={onDecided} />}
    </>}
    {readOnly && status === "pending" && <p className="muted">Only the creator can review personal preferences.</p>}
    {note && <DecisionNote title={note[0]} text={note[1]} learningId={resultingLearning} navigate={navigate} />}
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
  const mode = history ? "history" : "review";
  const reviews = useLastDefined(pending.data, mode);
  const decisions = useLastDefined(past.data, mode);
  const loading = history ? !past.data && !past.error : !pending.data && !pending.error;
  const previousHistory = decisions?.previous_offset;
  const nextHistory = decisions?.next_offset;
  const nextReview = reviews?.next_offset;
  const selected = params.get("item");
  const kind = params.get("kind") === "proposal" ? "proposal" : "consolidation";
  const error = pending.error ?? past.error;
  const [blankTitle, blankText] = blankState(history, history ? decisions?.pairs.length === 0 : reviews?.items.length === 0);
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
    <div className="workspace review-workspace">
      <aside className="rail" aria-label={history ? "Consolidation decisions" : "Pending reviews"}
        aria-busy={loading} inert={loading && !!(reviews ?? decisions)}>
        {error && <ErrorNotice message={error} onRetry={refresh} />}
        {!reviews && !decisions && !error && <p className="muted">Loading reviews...</p>}
        {reviews?.items.length === 0 && <p className="muted empty">{related ? "No reviews waiting for this learning." : "No reviews waiting for a decision."}</p>}
        {decisions?.pairs.length === 0 && <p className="muted empty">No decisions for this outcome.</p>}
        {reviews?.items.map((row) => <button className="result-card" key={row.id} aria-current={selected === row.id ? "true" : undefined}
          onClick={() => navigate({ item: row.id, kind: row.kind })}>
          <span className="metadata"><Badge value={row.action} />{row.audience === "personal" && <Badge value="personal" />}<span className="review-kind">{sentenceCase(row.kind)}</span></span>
          <PreviewText text={row.guidance} />
        </button>)}
        {reviews && (offset > 0 || reviews.next_offset !== null) && <div className="pagination">
          <button disabled={!offset} onClick={() => navigate({ reviewOffset: Math.max(0, offset - 25) || null, item: null })}>Previous</button>
          {nextReview != null && <button onClick={() => navigate({ reviewOffset: nextReview, item: null })}>Next</button>}
        </div>}
        {decisions?.pairs.map(({ latest, earlier }) => <div className="history-card" key={latest.id}>
          <button className="result-card" aria-current={selected === latest.id ? "true" : undefined}
            onClick={() => navigate({ item: latest.id, kind: "consolidation" })}>
            <PreviewText text={latest.rules[0]} /><PreviewText text={latest.rules[1]} />
            <span className="history-date"><Time value={latest.updated_at} /></span>
          </button>
          {earlier.length > 0 && <details><summary>{pluralize(earlier.length, "earlier comparison")}</summary>
            {earlier.map((row) => <button className="text-button" aria-current={selected === row.id ? "true" : undefined} key={row.id}
              onClick={() => navigate({ item: row.id, kind: "consolidation" })}>
              Revisions {row.inputs.map((input) => input.revision).join(" and ")}, <Time value={row.updated_at} />
            </button>)}
          </details>}
        </div>)}
        {(nextHistory != null || previousHistory != null) && <div className="pagination">
          {previousHistory != null && <button onClick={() => navigate({ historyOffset: previousHistory || null, item: null })}>Previous</button>}
          {nextHistory != null && <button onClick={() => navigate({ historyOffset: nextHistory, item: null })}>Next</button>}
        </div>}
      </aside>
      {selected ? <ReviewDetail id={selected} {...{ kind, history, openRevision, version, refresh, navigate }} />
        : <BlankState title={blankTitle}>{blankText}</BlankState>}
    </div>
  </>;
}
