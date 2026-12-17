# Getting started

Try the review queue with two fictional checkout rules, or [start an empty
graph](#1-start-a-local-graph) and save a correction yourself. Both examples
use repository-relative paths, so you can follow them without creating the
example source files.

If your team already hosts LoreGraph, sign in to the project's account page and
follow [Connect an agent to a hosted project](hosting.md#connect-an-agent-to-a-hosted-project).

## Try the review queue

Install Git, Make and Docker with Compose v2. Start Docker and run these commands.

```sh
git clone https://github.com/loregraph/loregraph.git
cd loregraph
make demo
```

The first run builds the explorer and downloads the local embedding model.
The demo has its own database and model cache. It uses a prepared merge
so you can try the review without signing in to a model provider.

1. Open the [review queue](http://127.0.0.1:8510/?view=review) and select
   **Send receipts and shipping notifications after the order commits.**
2. Expand **Candidate evidence** on each rule. A customer received a receipt
   for a rolled-back order, and a carrier saw a canceled shipment. Run
   `make demo-recall` in the checkout to see both rules before approval.
3. Read the **Proposed result** and click **Accept**. Run `make demo-recall`
   again. This time `checkout/confirmations.py` matches one rule. The command
   prints the original comments from `demo/receipt-review` and `demo/shipping-review`
   beneath the merged rule.

`make demo-stop` stops the demo and keeps your decision. Use `make demo`
to resume. To replay from the beginning, run `make demo-reset` to delete
the demo graph and its model cache, then run `make demo`. If port 8510 is
in use, start with `make demo DEMO_PORT=8511` and use the printed URL.

## 1. Start a local graph

Install Git, Make, [uv](https://docs.astral.sh/uv/) and Docker with the Compose plugin.
Start Docker. From a fresh clone, run the following commands. The Compose
defaults use ports 7474 and 7687. For a second repository on the same machine,
choose a separate Compose project, volume and ports as described in
[Database setup](database.md#configure-another-local-repository).

```sh
git clone https://github.com/loregraph/loregraph.git
cd loregraph
make up
```

`make up` copies the example configuration on first use, installs the locked
Python 3.13 environment, starts Neo4j and initializes the schema. It finishes
with `OK: LoreGraph is reachable.` You can rerun it with the same graph.
For the individual commands, see [Database setup](database.md#local-setup).
Run the remaining commands from this checkout.

## 2. Save a correction

Suppose a reviewer wrote, “A rolled-back order should never get a receipt.
Send the email after the commit.” Define the part of the repository this advice
applies to and save the decision with its evidence.

```sh
uv run loregraph module set checkout --glob 'checkout/**/*.py'
uv run loregraph remember "Send the order receipt after checkout commits." \
  --source-id "demo:receipt-review:1" \
  --evidence "A rolled-back order should never get a receipt. Send the email after the commit." \
  --evidence-file checkout/receipts.py \
  --module checkout
```

The first save downloads the embedding model. Later saves and searches can
use the local cache. The result contains a learning ID and a first revision.
The evidence file identifies where the correction came from. The module
lets the rule apply to other checkout files.

## 3. Recall it on a later task

Imagine you're adding a confirmation email in another checkout file.

```sh
uv run loregraph recall checkout/confirmations.py \
  --query "When should the customer get an order confirmation?" --explain
```

Look in `learnings` for “Send the order receipt after checkout commits.”
The file matches the checkout module even though it differs from the original
evidence file. To read the citation and revision history, copy the learning's
`id` into `uv run loregraph inspect <id>`.

## 4. Open the explorer

To see the result in a browser, install Node.js 22.12 or later and run

```sh
make explorer
```

Open [the local explorer](http://127.0.0.1:8502), select the receipt rule, and
expand **Original source** under **Source evidence**. The image below shows the
same rule in a larger fictional graph.

![Learnings screen with the checkout receipt rule selected, showing its condition, reason and the original review quote](images/learning-and-evidence.png)

Press Ctrl-C in the explorer terminal when you want to stop it. Keep Neo4j
running while you use the workers or connect an agent.

## 5. Run extraction and consolidation

Install the Codex CLI and sign in with `codex login`. The local workers use
that sign-in by default. From the LoreGraph checkout, start extraction in one
terminal.

```sh
uv run loregraph worker
```

Start consolidation in a second terminal and leave both running.

```sh
uv run loregraph consolidation worker
```

Both workers use the same repository `.env` as the rest of the setup. If you
use a different environment file, set `LOREGRAPH_ENV_FILE` to its path in both
terminals. To use the OpenAI API directly, set `LOREGRAPH_ANALYSIS_PROVIDER=openai`
and `LOREGRAPH_OPENAI_API_KEY` in that file before starting the workers.

To see extraction work, save a [sample excerpt](review.md#extract-and-review-a-conversation-excerpt)
as `excerpt.json` and run these commands from a third terminal.

```sh
uv run loregraph import-excerpt --queue-only excerpt.json
uv run loregraph job list
uv run loregraph proposal list
```

The extraction worker processes the queued excerpt. Run `uv run loregraph job
list` again to check for completion. The consolidation worker compares related
accepted rules as your graph grows. Review any suggested changes in the
explorer. [Consolidation and scheduling](review.md#consolidate-existing-guidance)

When you finish, stop each worker with Ctrl-C in its terminal. Run
`docker compose stop` to pause Neo4j and keep its data. Restart it with
`docker compose up -d --wait`.

## Use it in your own repository

[Give your repository its own database](database.md#configure-another-local-repository)
and follow [Agent setup](agents.md) to connect Codex or Claude Code.
Ask the agent to recall guidance for a task and its files. To queue feedback
from conversations for the workers, see [Agent capture setup](agents.md#capture-and-recall-through-codex-hooks).
