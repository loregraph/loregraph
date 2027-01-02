# Known-file recall: guidance for coding tasks

Across 78 synthetic edits, Loom retrieved every required rule for one more
edit. LoreGraph correctly withheld guidance on four more unrelated edits.

| Outcome | LoreGraph | Loom |
| --- | ---: | ---: |
| All required rules in the first three results | 35/42 (83.3%) | 36/42 (85.7%) |
| No guidance on unrelated edits | 27/36 (75.0%) | 23/36 (63.9%) |
| Held-out edits: all required rules in the first three | 12/12 | 12/12 |
| Held-out edits: no guidance on unrelated edits | 10/12 | 9/12 |

The [original 54 edits](retrieval/operations-v2.json) informed tuning.
Only the [24 follow-up edits](retrieval/known-file-followup.json) were held
out from tuning. The systems disagreed on just one of those edits: Loom
returned invoice rules for a CI runner label change.

## Method

Both systems received tasks from one synthetic repository with the target
files known in advance. LoreGraph used structured file paths and topic hints
derived from the task (`text_files_topics`). Loom used its code preset with
file and module filters (`scoped_code`). We checked whether the first three
results contained every required rule ID. On unrelated edits, only an empty
result counted as correct. This measures guidance before editing. File
discovery and patch quality were outside the test.

The saved records label the original tasks `holdout` and the held-out set
`followup`. Repeating Loom against the same LoreGraph results gave the same
counts.

[LoreGraph run](results/scoped-after.jsonl) · [Paired results](results/loom-scoped.jsonl) · [Loom repeat](results/loom-scoped-repeat.jsonl)

## Run

Follow the [local setup](README.md#run-locally) without the LoCoMo override.

```bash
uv run --locked python -m benchmarks.scoped_recall "$run_dir/scoped.jsonl"
uv run --locked python -m benchmarks.loom_scoped "$loom_url" \
  "$run_dir/loom-scoped.jsonl" --reference "$run_dir/scoped.jsonl"
```
