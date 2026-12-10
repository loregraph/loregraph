import { Attribution } from "./Actors";
import { humanize, type Citation, type Evidence, type OpenRevision, type LearningRef, type Rule } from "./api";
import { Prose } from "./Prose";

export function Badge({ value }: { value: string }) {
  return <span className="badge" data-value={value}>{humanize(value)}</span>;
}

export function ScopeAssessments({ annotations = [] }: { annotations: Rule["annotations"] }) {
  if (!annotations.length) return null;
  return <details className="annotations">
    <summary>Scope assessments ({annotations.length})</summary>
    {annotations.map((annotation, index) => <div key={index} className="annotation">
      <div className="metadata">
        {(annotation.scope.modules ?? []).map((module) => <code key={module}>{module}</code>)}
        {(annotation.scope.files ?? []).map((file) => <code key={file}>{file}</code>)}
        {annotation.risk_level && <Badge value={annotation.risk_level} />}
        {(annotation.tags ?? []).map((tag) => <Badge key={tag} value={tag} />)}
      </div>
      <Prose text={annotation.reason} />
      <div className="rule-field"><h4>Applies when</h4><Prose text={annotation.applicability} /></div>
      {annotation.limitation && <div className="rule-field"><h4>Limits</h4><Prose text={annotation.limitation} /></div>}
    </div>)}
  </details>;
}

export function RuleBody({ rule, showScope = true }: { rule: Rule; showScope?: boolean }) {
  const files = rule.scope?.files ?? [];
  const modules = rule.scope?.modules ?? [];
  return <>
    <div className="rule-text"><Prose text={rule.guidance} /></div>
    {[["Applies when", rule.applicability], ["Limits", rule.limitation], ["Why", rule.rationale]].map(([label, text]) =>
      text && <div className="rule-field" key={label}><h4>{label}</h4><Prose text={text} /></div>
    )}
    {showScope && <>
      <div className="rule-field">
        <h4>Scope</h4>
        <div className="scope-row">
          {modules.map((module) => <code key={module}>{module}</code>)}
          {files.map((file) => <code key={file}>{file}</code>)}
          {!files.length && !modules.length && <span className="muted">Repository-wide</span>}
        </div>
      </div>
      <ScopeAssessments annotations={rule.annotations} />
    </>}
  </>;
}

export function RevisionLink({ target, openRevision, label }: { target: LearningRef; openRevision: OpenRevision; label?: string }) {
  return <button className="text-button" onClick={() => openRevision(target)}>
    {label ?? `${target.learning_id.slice(0, 8)} · Revision ${target.revision}`}
  </button>;
}

export function EvidenceCard({ stance, quote, evidence, label }: { stance: string; quote: string; evidence?: Evidence; label?: string }) {
  return <article className="evidence-card">
    <div className="metadata"><Badge value={stance} />{label && <span className="source-id">{label}</span>}</div>
    <blockquote><Prose text={quote} /></blockquote>
    {evidence && <details>
      <summary>Original source</summary>
      <div className="source-id">{evidence.source_id}</div>
      <Attribution label="Submitted by" id={evidence.submitted_by} />
      <Prose text={evidence.text} />
      {!!evidence.files?.length && <div className="scope-row">{evidence.files.map((file) => <code key={file}>{file}</code>)}</div>}
      {evidence.context?.map(({ source_id, role, text }) => <div key={source_id} className="annotation"><h4>{role}</h4><Prose text={text} /></div>)}
    </details>}
  </article>;
}

export function Citations({ citations }: { citations: Citation[] }) {
  return <>{citations.map(({ evidence, stance, quote }, index) => <EvidenceCard key={`${evidence.id}/${index}`} {...{ evidence, stance, quote }} />)}</>;
}
