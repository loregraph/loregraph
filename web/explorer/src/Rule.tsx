import { Attribution } from "./Actors";
import {
  sentenceCase, type Citation, type ConsolidationAction, type Evidence, type EvidenceStance, type JobStatus, type LearningRef,
  type LearningStatus, type NodeKind, type OpenRevision, type ReviewStatus, type RiskLevel, type Rule, type ScopeTag,
} from "./api";
import { Prose } from "./Prose";

export const scopeTagLabels = {
  high_volume: "High volume", shared_infrastructure: "Shared infrastructure",
  concurrency_sensitive: "Concurrency sensitive", security_boundary: "Security boundary",
  compatibility_boundary: "Compatibility boundary", generated: "Generated",
} as const satisfies Record<ScopeTag, string>;

type Tone = "neutral" | "success" | "warning" | "danger" | "info" | "trait";
type ToneValue = LearningStatus | ReviewStatus | JobStatus | EvidenceStance | RiskLevel | ConsolidationAction;
const tones = {
  active: "success", accepted: "success", supports: "success",
  pending: "warning", medium: "warning", conflict: "warning",
  processing: "info",
  high: "danger", retired: "danger", retire: "danger", challenges: "danger", failed: "danger",
} as const satisfies Partial<Record<ToneValue, Tone>>;

const hasKey = <T extends object>(record: T, key: string): key is Extract<keyof T, string> => Object.hasOwn(record, key);

function toneOf(value: string): Tone {
  if (hasKey(tones, value)) return tones[value];
  return hasKey(scopeTagLabels, value) ? "trait" : "neutral";
}

export function Badge({ value, label }: { value: string; label?: string }) {
  return <span className="badge" data-tone={toneOf(value)}>{label ?? sentenceCase(value)}</span>;
}

export function RiskBadge({ risk }: { risk: RiskLevel }) {
  return <Badge value={risk} label={`${sentenceCase(risk)} risk`} />;
}

/** A named scope or topic. Entries without a kind, such as "Repository-wide", get a neutral marker. */
export type Entity = { kind?: Extract<NodeKind, "module" | "file" | "topic">; name: string };

export function scopeEntities(modules: readonly string[] = [], files: readonly string[] = [], fallback?: string): Entity[] {
  const entities: Entity[] = [
    ...modules.map((name) => ({ kind: "module" as const, name })),
    ...files.map((name) => ({ kind: "file" as const, name })),
  ];
  return entities.length || !fallback ? entities : [{ name: fallback }];
}

export function EntityList({ entities }: { entities: Entity[] }) {
  if (!entities.length) return null;
  return <ul className="entity-list">
    {entities.map(({ kind, name }) => <li key={`${kind}/${name}`} data-kind={kind} title={name}>
      <span className="entity-name"><bdi>{name}</bdi></span>
    </li>)}
  </ul>;
}

export function ScopeAssessments({ annotations = [] }: { annotations: Rule["annotations"] }) {
  if (!annotations.length) return null;
  return <details className="annotations">
    <summary>Scope assessments ({annotations.length})</summary>
    {annotations.map((annotation, index) => <div key={index} className="annotation">
      <div className="metadata">
        {annotation.risk_level && <RiskBadge risk={annotation.risk_level} />}
        {(annotation.tags ?? []).map((tag) => <Badge key={tag} value={tag} />)}
        <EntityList entities={scopeEntities(annotation.scope.modules, annotation.scope.files)} />
      </div>
      <Prose text={annotation.reason} />
      <div className="rule-field"><h4>Applies when</h4><Prose text={annotation.applicability} /></div>
      {annotation.limitation && <div className="rule-field"><h4>Limits</h4><Prose text={annotation.limitation} /></div>}
    </div>)}
  </details>;
}

export function RuleBody({ rule, showScope = true }: { rule: Rule; showScope?: boolean }) {
  return <>
    <div className="rule-text"><Prose text={rule.guidance} /></div>
    {[["Applies when", rule.applicability], ["Limits", rule.limitation], ["Why", rule.rationale]].map(([label, text]) =>
      text && <div className="rule-field" key={label}><h4>{label}</h4><Prose text={text} /></div>
    )}
    {showScope && <>
      <div className="rule-field">
        <h4>Scope</h4>
        <EntityList entities={scopeEntities(rule.scope?.modules, rule.scope?.files, "Repository-wide")} />
      </div>
      <ScopeAssessments annotations={rule.annotations} />
    </>}
  </>;
}

export function RevisionLink({ target, openRevision, label }: { target: LearningRef; openRevision: OpenRevision; label?: string }) {
  return <button className="text-button" title={`Learning ${target.learning_id}`} onClick={() => openRevision(target)}>
    {label ?? `Open revision ${target.revision}`}
  </button>;
}

export function EvidenceCard({ stance, quote, evidence, label }: { stance: string; quote: string; evidence?: Evidence; label?: string }) {
  return <article className="evidence-card">
    <div className="metadata"><Badge value={stance} />{label && <span className="source-id">{label}</span>}</div>
    <blockquote><Prose text={quote} /></blockquote>
    {evidence && <details>
      <summary>Original source</summary>
      <div className="metadata">
        <span className="source-id">{evidence.source_id}</span>
        <Attribution action="Submitted" id={evidence.submitted_by} at={evidence.created_at} />
      </div>
      <Prose text={evidence.text} />
      <EntityList entities={scopeEntities([], evidence.files)} />
      {evidence.context?.map(({ source_id, role, text }) => <div key={source_id} className="annotation"><h4>{sentenceCase(role)}</h4><Prose text={text} /></div>)}
    </details>}
  </article>;
}

export function Citations({ citations }: { citations: Citation[] }) {
  return <>{citations.map(({ evidence, stance, quote }, index) => <EvidenceCard key={`${evidence.id}/${index}`} {...{ evidence, stance, quote }} />)}</>;
}
