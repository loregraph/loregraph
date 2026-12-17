import { useEffect, useState } from "react";

import type { components } from "./schema";

type Model = components["schemas"];
export type Actor = Model["Actor"];
export type LearningRef = Model["LearningRef"];
export type Rule = Model["GuidanceContent"];
export type Evidence = Model["Evidence"];
export type Citation = Model["EvidenceCitation"];
export type Reference = Model["EvidenceReference"];
export type Learning = Model["Learning"];
export type LearningPage = Model["LearningPage"];
export type Module = Model["ModuleInput"];
export type GraphNode = Model["GraphNode"];
export type GraphNetwork = Model["GraphNetwork"];
export type GraphQuery = Model["GraphQuery"];
export type GraphRelationship = Model["GraphRelationship"];
export type NodeKind = Model["NodeKind"];
export type Neighbor = Model["GraphNeighbor"];
export type GraphPage = Model["GraphPage"];
export type ReviewKind = Model["ReviewKind"];
export type ReviewPage = Model["ReviewPage"];
export type Proposal = Model["Proposal"];
export type Candidate = Model["SynthesisLearning"];
export type Decision = Model["ConsolidationDecision"];
export type Consolidation = Model["Consolidation"];
export type HistoryPage = Model["ConsolidationHistoryPage"];
export type HistoryOutcome = Model["HistoryOutcome"];
export type ReviewStatus = Model["ReviewStatus"];
export type ProposalEdit = Model["ProposalEdit"];
export type ConsolidationEdit = Model["ConsolidationEdit"];
export type ReviewRequest = Model["ReviewRequest"];
export type ScopeTag = Model["ScopeTag"];
export type RiskLevel = Model["RiskLevel"];
export type EvidenceStance = Model["EvidenceStance"];
export type LearningStatus = Model["LearningStatus"];
export type ConsolidationAction = Model["ConsolidationAction"];
export type JobStatus = Model["JobStatus"];
export type Topic = Model["Topic"];
export type TopicAssignment = Model["TopicAssignment"];

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, signal?: AbortSignal, init?: RequestInit, prefix = "api/explorer"): Promise<T> {
  let response: Response;
  try {
    response = await fetch(prefix + path, { ...init, signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError(0, "LoreGraph is not responding. Check that the server is running, then try again.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const details = Array.isArray(data?.detail)
      ? data.detail.map((issue: { msg: string }) => issue.msg).join(" ")
      : data?.detail || (response.status >= 500
        ? "LoreGraph hit an unexpected problem. Try again in a moment."
        : "LoreGraph could not complete the request.");
    throw new ApiError(response.status, details);
  }
  return response.json() as Promise<T>;
}

/** A missing record, or an identifier in the URL that could never match one. */
export const isMissing = (status?: number) => status === 404 || status === 422;

export function useResource<T>(path: string | null, version = 0, prefix = "api/explorer") {
  const key = path ? `${version}:${path}` : "";
  const [result, setResult] = useState<{ key: string; data?: T; error?: string; status?: number }>({ key: "" });
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    api<T>(path, controller.signal, undefined, prefix).then(
      (data) => {
        if (!controller.signal.aborted) setResult({ key, data });
      },
      (error: Error) => {
        if (!controller.signal.aborted) setResult({ key, error: error.message, status: error instanceof ApiError ? error.status : undefined });
      },
    );
    return () => controller.abort();
  }, [key, path, prefix]);
  return result.key === key ? result : { key };
}

/** Returns the newest defined value, or the last one from the same scope while the next is loading. */
export function useLastDefined<T>(value: T | undefined, scope = "") {
  const [last, setLast] = useState<{ scope: string; value?: T }>({ scope, value });
  // Updating during render keeps the previous value on screen without an empty frame.
  if (value !== undefined && (value !== last.value || scope !== last.scope)) setLast({ scope, value });
  return value ?? (last.scope === scope ? last.value : undefined);
}

export type Navigate = (changes: Record<string, string | number | null>, replace?: boolean) => void;
export type OpenRevision = (ref: LearningRef) => void;
export type GraphFocus =
  | { kind: "revision"; identifier: string; revision: number }
  | { kind: Exclude<NodeKind, "revision">; identifier: string };
export type OpenGraph = (focus: GraphFocus) => void;
export type OpenTopic = (topicId: string) => void;
export const sentenceCase = (value: string) => {
  const text = value.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};
/** Formats a count with its noun, such as "1 revision" or "3 revisions". */
export const pluralize = (count: number, singular: string, plural = `${singular}s`) =>
  `${count} ${count === 1 ? singular : plural}`;

export function graphPath(focus: GraphFocus, offset = 0) {
  const query = new URLSearchParams({
    kind: focus.kind,
    identifier: focus.identifier,
    offset: String(offset),
  });
  if (focus.kind === "revision") query.set("revision", String(focus.revision));
  return "/graph?" + query;
}
