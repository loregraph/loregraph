# Getting started

Save a code-review correction, then retrieve it on a different task. This
walkthrough gives a fictional checkout repository its own local Neo4j graph.
The CLI accepts repository-relative paths, so you can follow it without
creating the example source files.

If your team already hosts LoreGraph, sign in to the project's account page and
follow [Connect an agent to a hosted project](hosting.md#connect-an-agent-to-a-hosted-project).

## 1. Start a local graph

Install Git, Make, [uv](https://docs.astral.sh/uv/) and Docker with the Compose plugin.
Start Docker. From a fresh clone, run the following commands. The Compose
defaults use ports 7474 and 7687. For a second repository on the same machine,
choose a separate Compose project, volume and ports as described in
[Database setup](database.md#configure-another-local-repository).

```sh
git clone https://github.com/agustincosta/loregraph.git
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

![Checkout receipt rule with the original review quote](images/learning-and-evidence.png)

Press Ctrl-C to stop the explorer. Run `docker compose stop` to pause the
database and keep its data. Restart it with `docker compose up -d --wait`.

## Use it in your own repository

[Give your repository its own database](database.md#configure-another-local-repository)
and follow [Agent setup](agents.md) to connect Codex or Claude Code.
Ask the agent to recall guidance for a task and its files.
To have LoreGraph propose learnings from conversation
excerpts, see [Extraction and consolidation](review.md). That workflow uses
the signed-in Codex CLI and sends the selected context to its model provider.
