# Extract and consolidate learnings

Extraction turns an excerpt into a proposal. Consolidation compares rules already in the graph. Review both kinds of change in the [explorer](explorer.md) or with the CLI.

## Extract and review a conversation excerpt

Store a selected excerpt in a JSON file using this shape:

```json
{
  "source_id": "conversation:123:message:7",
  "text": "For src/export.py, use the standard CSV writer. It handles quoting correctly.",
  "files": ["src/export.py"]
}
```

Use real source IDs or generate one once for an excerpt. `text` is the original
wording; do not replace it with a summary. `files` records provenance.

```sh
uv run loregraph import-excerpt excerpt.json
uv run loregraph proposal list
uv run loregraph proposal inspect <proposal-id>
uv run loregraph proposal accept <proposal-id> --expected-version 1 \
  "Checked the quote and file scope against the original correction."
uv run loregraph proposal dismiss <another-proposal-id> --expected-version 1 \
  "This was a temporary task request."
```

Extraction sends the selected text, its authored context, and related evidence
and guidance to the configured model provider. Embeddings run on the LoreGraph
host. Choose a provider that may receive the repository’s selected evidence.

- **Local development** uses the installed, signed-in Codex CLI by default. It runs in a read-only temporary directory with structured output.
- **Hosted workers** can call the OpenAI Responses API directly. The optional Compose services select `openai`. For a worker run from a checkout, set `LOREGRAPH_ANALYSIS_PROVIDER=openai` and `LOREGRAPH_OPENAI_API_KEY` in its repository environment file. Set `LOREGRAPH_OPENAI_MODEL` to override `gpt-6.2-sol` with a model supporting structured outputs. [Hosted worker setup](deploy.md#3-enable-openai-workers)

Evidence is committed before extraction. Failed jobs retain it for inspection
and retry with `job inspect <id>` and `job process <id>`. An identical import
returns the same job, including its completed proposals. `--queue-only` saves
the excerpt without calling the provider. `job list` shows captured work.

`ExtractionJob` stores the durable work queue: which evidence needs processing,
its status, attempts, worker claim and lease, failures, and resulting proposals.
It lives in Neo4j so saving evidence and enqueueing work commit together without
another database. Workers use it to retry failures and recover interrupted work;
recall does not use jobs as guidance. Exclude jobs and proposals from the normal
knowledge view and inspect them when debugging extraction.

Proposals have no effect on recall until accepted. Each contains a verbatim
supporting quote, original extracted content, current content, and a version.
The worker suggests `shared` for repository guidance or `personal` for the
submitter’s preferences in the `audience` field. It looks for related shared rules
and the submitter’s own preferences. A personal proposal requires an identified
submitter. Only that person can edit, approve or dismiss it, or change a shared
draft into a personal one. A revision or reinforcement must match the target's
audience and, for a preference, its owner.

To edit one, save a JSON object with `expected_version` and complete `content`,
then run `proposal edit <id> edit.json`. Content includes guidance fields, `quote`,
`scope`, `exception_to`, `supersedes`, `citations`, `action`, and `target`. Inspect
and check relationship targets before adding them. Stale edits or reviews fail.
Acceptance creates or revises the learning and records the review in one
transaction; identical retries are safe.

## Troubleshoot a failed job

The worker prints the reason and an inspection command with the job ID.
Read the `error` field with `loregraph job inspect <id>` for extraction or
`loregraph consolidation inspect <id>` for a comparison.

| What the worker reports | What to check |
| --- | --- |
| The provider rejected the output schema | Check the worker version and whether the configured provider supports the structured output LoreGraph requests. |
| OpenAI authentication or model access failed | Check the worker’s project API key, its permissions and `LOREGRAPH_OPENAI_MODEL`. |
| OpenAI declined the request or returned incomplete output | Review the saved evidence for a refusal. For incomplete output, retry and check the model’s output limits if it repeats. |
| Codex authentication failed | Run `codex login status` as the user running the worker and verify the credentials used by its provider. |
| The provider denied access | Check whether the worker account can use the configured model. |
| The provider reached a rate or usage limit | Check the account’s available usage and retry when it has capacity. |
| The provider service failed or the request timed out | Check provider availability and the worker’s network connection. When LoreGraph stops a run at its own deadline, the message gives the timeout in seconds. |
| Codex finished with missing or invalid JSON | Retry the saved job. If it happens again, check compatibility between the CLI, model and output schema. |
| Codex could not start or exited with an unrecognized error | Check the installed CLI, the worker’s PATH and its provider configuration. An unrecognized exit includes the numeric exit status. |

After correcting the cause, run `loregraph job process <id>` or
`loregraph consolidation process <id>` on the worker host. Reuse the same
ID to keep the original evidence. A successful retry clears the error.
New diagnostics omit raw provider output, prompts and credentials. Earlier
failed jobs keep their recorded message until the next attempt.

## Learn a reusable decision from several sources

A learning can include `applicability`, `limitation`, `derivation` (`explicit` or
`inferred`), and `rationale_derivation`. The source remains separate from the
interpretation. A correction in one file can support a repository-wide principle
when its condition applies elsewhere; existing hard scopes remain in force until
a reviewed revision changes them.

Synthesis searches existing guidance across scopes using text and vectors, adds
file-related guidance, and retrieves related evidence through full-text and file
links. These queries run before one model call. It considers current, active
guidance; the model cannot request another search round. The related context is
bounded to 40,000 JSON characters. It proposes:

- `create`: a distinct learning, with no target.
- `reinforce`: more evidence for an unchanged rule; requires a target learning ID
  and revision and preserves every guidance and scope field.
- `revise`: a changed rule or scope, targeting the inspected revision.

It can also return an empty proposal list with a required explanation. The job
then completes with its source evidence preserved, the explanation saved as
`result_reason`, and no guidance added. `job inspect` exposes that explanation.
For example, changing the names and payloads of a feature's tools several
times usually records how the feature was designed. Extraction should return
no proposal unless the feedback also establishes a criterion for future work.
A standing permission or compatibility constraint can qualify even in one module.
New rules proposed by the extractor have empty relationship lists. Reinforcement
and revision copy both relationship lists from the inspected target. To add, remove, or
change an exception or replacement, inspect the target and use `proposal edit`
before acceptance. This also applies to older pending proposals whose original
extraction changed links.

```mermaid
flowchart LR
    E["Save evidence and queue job"] --> Q["Search related guidance and evidence"]
    Q --> M["One synthesis call"]
    M --> N["No durable change: complete job"]
    M --> P["Create, reinforce, or revise proposal"]
    P --> R["Review"]
    R --> A["Accept into current guidance"]
    R --> D["Dismiss; retain evidence"]
```

Proposals do not enter recall until accepted. Target citations are inherited;
additional `citations` reference saved sources using `source_id`, a verbatim
`quote`, and `stance` (`supports` or `challenges`). New primary evidence uses
`evidence_stance`, defaulting to `supports`. Each revision needs supporting
evidence; counterevidence stays inspectable and is counted separately. Citation
counts count source records, not independent conversations or confidence.

Inspect returns every revision with its complete `citations`. The singular
`evidence` field identifies the primary source for compatibility. Old support
edges without a selected quote cite their original full text. Adding evidence
creates a revision even if the rule's wording stays the same.

For explicit submissions, the MCP `remember` and `revise` tools accept these
fields. The CLI supports complete JSON inputs:

```sh
uv run loregraph remember-json learning.json
uv run loregraph revise-json <learning-id> revision.json
```

These use `RememberInput` and `ReviseInput` respectively; the latter requires
`expected_revision`. The primary `evidence` contains original text and a stable
source ID. `quote` optionally selects part of that text. Additional citations
reference sources already saved through capture, import, or another learning.
Direct revision replaces its evidence set, so include prior citations that
still apply. Proposal acceptance inherits the target's citations automatically.
Resubmitting an identical guidance and citation set leaves the current revision
unchanged, even if another citation in that set is named as the primary source.
New evidence, a changed quote or stance, or changed guidance creates a revision.

Extraction distinguishes durable corrections and standing rules from requests
that only specify the current task. A follow-up matters when it adds a reusable
criterion or boundary. Feedback about excessive work should describe how to
choose a proportionate implementation, with the original feature retained as
evidence. Compare that criterion with existing guidance before adding a rule;
semantic consolidation still requires review. Historical snapshots are retained.
Later revisions of consolidated guidance can retain the same supersession links;
they do not retarget those links to newer versions of the replaced learning.

The MCP `propose(evidence)` tool queues synthesis for the separate worker.
For surrounding conversation context, evidence accepts a `context` array of
`{source_id, role, text}` messages, with `role` set to `user` or `assistant`.
Assistant messages explain the rejected implementation; they do not establish
the user's preferences and cannot be substituted for supporting quotes.

## Consolidate existing guidance

The worker compares shared rules with other shared rules. It compares each
person's preferences separately, even when several people cite the same file
or evidence. Only the owner can review a personal comparison, including a
conflict or a proposal to retire both inputs. Manual scans and pending review
lists cover shared guidance and your own preferences. The scheduled worker
processes all owners' comparisons.

Consolidation finds repeated, related, or opposing accepted learnings and records
a reviewable decision. `scan` uses local full-text/vector indexes, shared scope,
and shared evidence to find bounded candidate pairs. Each pair pins both input
revisions and is queued once per version of the consolidation instructions.
When the instructions change and the application bumps their version, the next
scan revisits current revisions. It archives older machine decisions and pending
work under the Neo4j label `ArchivedConsolidation`. Fresh comparisons have new
IDs, so an open review page cannot approve a replacement by mistake. Human
acceptances and dismissals stay in history and close those exact revision pairs.
Hover over **Proposed by** on the review page to see which prompt version
produced the comparison.
It is a candidate heuristic, not an exhaustive comparison of every rule pair.

```sh
uv run loregraph consolidation scan --limit 20
uv run loregraph consolidation list
uv run loregraph consolidation worker
```

By default the worker scans up to 20 new revisions initially and every minute, then analyzes
pairs sequentially in this separate process. It sends both revisions, their
evidence, and module definitions to the same configured provider used for extraction.

To run consolidation at fixed times, set a five-field cron expression in that
repository's environment file. For example, this starts a batch at 03:00 UTC
every weekday:

```dotenv
LOREGRAPH_CONSOLIDATION_SCHEDULE="0 3 * * 1-5"
```

Start or restart `loregraph consolidation worker` on the host and leave it
running. It prints its next start time and waits until then before scanning or
processing queued pairs. Each run scans all outstanding revisions in batches
of 20 and processes eligible pairs sequentially. After it finishes, the worker
waits for the next future time. Runs missed during downtime or a long batch
are skipped. Raw conversation extraction uses its own worker.

`--once` runs immediately and processes at most one pair. `--drain` runs the
full batch immediately and exits when no pair is eligible.
A three-minute claim lease permits recovery; failures become eligible again after 30
seconds, up to three automatic attempts. When the last lease expires the next
poll marks the pair `failed`. Use `consolidation process ID` to retry it. No worker decision activates a rewrite automatically.

| Decision | Effect after review |
| --- | --- |
| `keep` | Record why no change is needed; the worker completes this without a review request |
| `retire` | Stop recalling one or both named inputs after approval. Preserve their revisions and evidence. |
| `merge` | Revise one input and supersede the other, preserving both sets of evidence and annotations |
| `exception` | Revise one input as an exception to the other |
| `supersede` | Record an evidenced changed decision and replace the other input |
| `conflict` | Flag both claims in recall without choosing a winner |

```sh
uv run loregraph consolidation inspect ID
uv run loregraph consolidation edit ID decision.json
uv run loregraph consolidation accept ID --expected-version 2 "Reviewed the evidence and conditions."
uv run loregraph consolidation dismiss ID --expected-version 2 "These rules address different decisions."
```

`decision.json` contains `expected_version` and `decision`. A rewrite decision
requires `action`, `reason`, `target: {learning_id, revision}`, complete `content`,
and `citations: [{source_id, quote, stance}]`. Merge and supersede must link the
other input through `content.supersedes`; exception uses `content.exception_to`.
Before comparing the rules, the worker checks each input against its own
evidence. If the whole learning restates a one-off feature spec, it can propose
retirement and explain why. In the inbox, review the inputs marked **Proposed
for retirement**. Acceptance removes only those inputs from recall. Dismissal
leaves them active. The worker never retires guidance automatically.

If you would retire both inputs and the worker suggested another action,
choose **Retire both** in the review queue. Enter a reason and save the draft.
Check both marked inputs before selecting **Accept retirement of both**.
If either revision is out of date, the review leaves both rules unchanged.

Until you accept a retirement, both inputs remain eligible for other comparisons.
After a retirement, revision or replacement, the worker skips queued pairs
involving the old revision. The explorer and `consolidation list --status pending`
also exclude those pairs, even if a comparison finished after the change.
Use `consolidation inspect ID` to see the saved comparison and its evidence.

A retirement decision supplies `action`, `reason`, and `retire_targets` with
the exact learning ID and revision of each input to retire. The review uses
the citations already attached to those revisions. Keep and conflict contain
only `action` and `reason`. A queued pair can also be
edited and reviewed locally without calling the provider.

Acceptance checks both inputs are still current, active, and unsuperseded in the
same transaction as the change. Each rewrite adds only its required link
between the two inputs. The revised input keeps its existing links and their
types. A merge also carries over the other input's exceptions. Reconcile active
exceptions before revising or superseding the base they point to. An exception
decision revises one input, so this check applies only to that input. A merge cannot drop
annotations or change an evidence source's stance. Review still needs to verify
the meaning of the scope, conditions, limitations, and evidence; similarity or
recency does not establish which instruction wins. Dismissed and unchanged pairs
remain in the audit history. Accepted conflicts stop appearing after an input
is revised, retired, or superseded.

MCP exposes `consolidation_scan`, `consolidation_list`, `consolidation_inspect`,
`consolidation_edit`, `consolidation_accept`, and `consolidation_dismiss`. Its scan
only queues work; processing happens in the separate worker.
