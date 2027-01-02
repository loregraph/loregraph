# LoreGraph

LoreGraph helps coding agents remember what reviewers taught them about a repository. An agent can recall a decision when it works on a related file and show the review comment behind it.

[Try the demo](#try-the-demo) · [Install LoreGraph](docs/README.md#install-loregraph) · [Connect an agent](docs/agents.md) · [Benchmarks](benchmarks/README.md)

Two reviews catch the same checkout bug. One asks for receipt emails to wait until the order commits. The other asks the same of shipping notifications. LoreGraph proposes a single rule. The reviewer can compare both quotes, edit the wording, and decide whether to merge.

![Review queue showing the receipt and shipping rules side by side, the proposed merged rule with both review quotes, and the Accept and Dismiss buttons](docs/images/review-a-proposed-merge.png)

## Try the demo

With Git, Make and Docker Compose installed, start Docker and run these commands.

```sh
git clone https://github.com/loregraph/loregraph.git
cd loregraph
make demo
```

Open the [demo review queue](http://127.0.0.1:8510/?view=review), select the checkout merge above and click **Accept**. Run `make demo-recall` to see which rule applies to `checkout/confirmations.py` and read both review comments. The proposal is prepared in advance and the demo runs without a model-provider account.

[Demo walkthrough and cleanup](docs/getting-started.md#try-the-review-queue) · [Start your own graph](docs/getting-started.md#1-start-a-local-graph)

## Install LoreGraph

Run a personal graph on your laptop with `make up`. For a shared graph, use Terraform to provision a VM in one apply or run Docker Compose on a server you already have. On AWS, an OpenAI key in the deployment's Secrets Manager secret starts both workers automatically. [Step-by-step options](docs/README.md#install-loregraph)

For several repositories on one host, run `loregraph project create billing` once per repository, using a different name each time. Each project gets its own Neo4j database, invitations and MCP endpoint. [Host several projects on one service](docs/hosting.md#host-several-projects-on-one-service)

Each MCP tool tells clients whether it only reads data, can replace or remove existing state, is safe to repeat, and interacts with systems outside the repository’s LoreGraph service.

## Get your agent to recall guidance

Hosted users can find both commands on the project's account page under their agent. After [connecting the repository over MCP](docs/agents.md), run the setup command on your own machine to install the skill and add a reminder to your global instructions:

```sh
uv run loregraph setup-agent codex   # or claude or opencode
```

Run this from the LoreGraph checkout, or omit `uv run` with the CLI installed. In a fresh session, ask for a code review and check that the agent calls `recall` before reporting findings. [Preview changes and see file locations](docs/agents.md#install-the-skill-and-instructions)

## How it works

- **Save a decision with its source.** Record an explicit correction directly, or submit an excerpt for a worker to extract a proposed rule.
- **Separate team guidance from [personal preferences](docs/learnings.md#shared-guidance-and-personal-preferences).** Agents recall shared guidance and your own relevant preferences. Teammates can look up your preferences. Only you can edit, consolidate or retire them.
- **Recall it where it applies.** Codex and Claude Code can query LoreGraph over MCP with the task, known files and relevant catalog topics. Paths also select matching modules. LoreGraph can withhold guidance for unrelated edits in a familiar file. Each repository has its own Neo4j graph.
- **Explore connections.** Open [Graph → Query with Cypher](docs/explorer.md#query-the-graph) to find related learnings, evidence, files, modules and topics. On a shared project, read-only queries run in your browser on the graph you loaded.
- **Review changes over time.** Reviewers can merge overlapping rules, preserve exceptions and flag conflicts. If neither rule is worth keeping, [retire both in the review queue](docs/explorer.md#explore-learnings-and-review-changes). Other comparisons involving retired rules leave the queue. The graph keeps the evidence and earlier revisions.

Embeddings run locally. Optional workers turn selected evidence into proposals using the Codex CLI on a developer machine or the OpenAI API in a hosted deployment. Hosted workers default to `gpt-6.2-sol`. [Hosted worker setup](docs/deploy.md#3-enable-openai-workers)

The Python wheel includes the explorer, its third-party license notices and both agent skills. [Install the explorer from a wheel](docs/explorer.md#install-from-a-wheel) · [Connect an agent](docs/agents.md)

Hosted agents connect over MCP by asking you to approve them in the browser (OAuth) or with a personal token. Hosted sign-in, account and error pages use the explorer’s light and dark themes. Disconnect an app or revoke a token from your account page. Give personal tokens names, choose how long they last, and use their masked prefixes and last-used dates to tell them apart. A missing page or a server error shows a page with a way back, not raw JSON. [Set up hosted sign-in](docs/deploy.md)

If a worker fails, it prints an inspection command. The saved job explains what to check before retrying. [Troubleshoot a failed job](docs/review.md#troubleshoot-a-failed-job)

## License and credit

LoreGraph is available under the [MIT license](LICENSE). If you build something with LoreGraph, I’d appreciate a link back to this repository.
