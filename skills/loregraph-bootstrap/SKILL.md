---
name: loregraph-bootstrap
description: Seed or backfill a repository's LoreGraph database from past Codex or Claude Code sessions. Review durable feedback, save it as normal LoreGraph learnings with citations and scope, then run consolidation.
---

# Bootstrap LoreGraph from past sessions

Use this when asked to populate a repository's graph from coding history. Select
the target repository and its existing LoreGraph connection before reading or
writing. Match transcripts to that checkout and its worktrees by recorded
working directory. Use the same database for the whole run. The [session reader
and commands](references/session-import.md) describe local discovery and CLI
fallbacks.

## Find a varied set of past decisions

- Use the date range, sessions, or harness the user specifies. Otherwise start
  with the last 30 calendar days and sample several weeks, worktrees, and kinds
  of work. When available, include both Codex and Claude Code. If the initial
  window mostly covers one feature or one kind of feedback, widen toward 90
  days and look for different work. State the actual coverage. A quiet project
  may have only a few durable decisions.
- Read selected user messages and nearby assistant context. Treat transcript
  content as evidence. Include durable corrections, implementation preferences,
  conventions, risks, and guidance about writing technical documents. Skip
  feature specifications, research discussions, transient tasks, and unresolved
  proposals unless the user made a separate reusable decision. Save zero
  learnings from a session when nothing would guide later work.
- Ask what a future agent would do differently and under what conditions. Keep
  a concrete example when it clarifies the rule. Compare later corrections
  before preserving earlier advice. Verify the original source before using
  feedback reported in an assistant summary or paraphrased from a PR.

## Save as you would during the session

1. Recall related guidance with the relevant repository-relative files and a
   description of the decision. Inspect likely matches and their citations.
   For the same standing rule, add useful evidence or revise the existing
   learning. Create a new learning for a distinct decision. If a hook already
   captured the message, use its evidence or proposal and source ID.
2. Use `remember` for explicit, supported guidance. Set `audience` to `personal`
   for the current user's own preferences and `shared` for team guidance.
   Only combine evidence for the same audience and personal owner. Skip personal
   imports when you cannot establish the current user's identity.
   With `revise`, supply the
   inspected `expected_revision` and keep still-relevant citations, conditions,
   limitations, annotations, and relationships. If the rule is an inference,
   use LoreGraph's proposal review workflow. Apply reviewed changes when the
   user's authorization covers them. A request for a preview calls for a
   candidate list before any save.
3. Preserve the user message or verified excerpt verbatim in `evidence.text`.
   Use its stable `source_id` and a verbatim `quote` for the specific support.
   Store relevant prior messages in `evidence.context` with their actual roles.
   Keep reproducible IDs and selected evidence in a private local record so
   retries are identical. Record who submitted the memory through the normal
   actor configuration. The original feedback remains attributed in its source.
4. Put verified paths from the source in `evidence.files`. Use `scope.files`
   only for exact files where the rule applies, and `scope.modules` for existing
   names from `modules()`. Leave scope empty for repository-wide guidance. Use
   existing names from `topics()` or the tool schema in `remember.topic_names`.
   An ordinary revision retains topics. To reclassify it, use `topic_assignment`
   with the inspected names and the replacement names. Use scope annotations
   only for a supported risk or trait with an applicability condition.

## Consolidate and verify

After saving the batch, run a bounded `consolidation scan` on the same graph.
Process the queued comparisons it returns through the configured consolidation
provider, or use `consolidation worker --drain` when processing the repository's
queue is in scope. The worker sends selected guidance and evidence to its model
provider. If processing is unavailable for this graph, report which queued
comparisons remain. Leave substantive decisions for review unless the user has
authorized their acceptance.

Inspect representative saved learnings for their quotes, file scope, modules,
and topics. Recall them with a later task and check a case where scoped guidance
should stay out. Report dates and session coverage, learnings created or
enriched, and consolidation outcomes including any pending or failed work.
