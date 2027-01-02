# LoCoMo: finding evidence in conversations

LoreGraph found a cited turn in the first five results for **930 of 1,527
questions**. Loom found one for **746**. That difference is 12 percentage points.

| Evidence retrieved | LoreGraph | Loom |
| --- | ---: | ---: |
| First result is a cited turn | 538 (35.2%) | 382 (25.0%) |
| At least one cited turn in the first five | 930 (60.9%) | 746 (48.9%) |
| At least one cited turn in the first ten | 1,080 (70.7%) | 937 (61.4%) |
| Every cited turn in the first ten | 884 (57.9%) | 759 (49.7%) |

After rebuilding both stores, the top-ten hit rates were **70.7%** for
LoreGraph and **61.2%** for Loom. LoreGraph led on this measure in all ten
conversations in both runs. The repeat used the same questions.

Most of the difference came from questions citing one turn. LoreGraph found
that turn in the first ten results for 820/1,122 questions and Loom for
699/1,122. When questions cited two turns, the systems found both for
56/226 and 53/226 questions respectively.

## Method

Both systems indexed all 5,882 turns from the ten [LoCoMo](https://github.com/snap-research/locomo)
conversations, one conversation at a time. Each passage included the date,
speaker, text and any image caption. Both received the original question.
We scored retrieved turn IDs against the cited evidence, excluding 446
adversarial questions and 13 with missing or unresolved citations.
These scores measure retrieval, not answer accuracy.

[First run](results/locomo.jsonl) · [Repeat](results/locomo-repeat.jsonl)

## Run

Follow the [local setup](README.md#run-locally) with the LoCoMo override.
The loader checks the dataset checksum. Use a fresh work directory for each
independent run, or reuse it to resume an interrupted run.

```bash
curl -fL -o "$run_dir/locomo10.json" \
  https://raw.githubusercontent.com/snap-research/locomo/3eb6f2c585f5e1699204e3c3bdf7adc5c28cb376/data/locomo10.json
uv run --locked python -m benchmarks.conversation_recall \
  "$run_dir/locomo10.json" "$loom_url" "$run_dir/locomo.jsonl" \
  --work-dir "$run_dir/checkpoints"
```
