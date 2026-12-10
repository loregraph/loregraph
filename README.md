# LoreGraph

LoreGraph helps coding agents remember what reviewers taught them about a repository. An agent can recall a decision when it works on a related file and show the review comment behind it.

[Try it locally](#try-it-locally) · [Connect an agent](docs/agents.md) · [Host it for a team](docs/deploy.md) · [Documentation](docs/README.md)

Two reviews catch the same checkout bug. One asks for receipt emails to wait until the order commits. The other asks the same of shipping notifications. LoreGraph proposes a single rule. The reviewer can compare both quotes, edit the wording, and decide whether to merge.

![Review queue showing two checkout rules, their original evidence and a proposed merge](docs/images/review-a-proposed-merge.png)

## Try it locally

With Git, Make, [uv](https://docs.astral.sh/uv/) and Docker Compose installed, start Docker and run these commands.

```sh
git clone https://github.com/agustincosta/loregraph.git
cd loregraph
make up
```

When you see `OK: LoreGraph is reachable.`, [save a review comment and recall it from a different file](docs/getting-started.md#2-save-a-correction). You can try this with a local database before connecting an agent or model provider.

## How it works

- **Save a decision with its source.** Record an explicit correction directly, or submit an excerpt for a worker to extract a proposed rule.
- **Recall it where it applies.** Codex and Claude Code can query LoreGraph over MCP using the task, changed files and topics. Each repository has its own Neo4j graph.
- **Review changes over time.** Reviewers can merge overlapping rules, preserve exceptions and flag conflicts. The graph keeps the evidence and earlier revisions.

Embeddings run locally. Optional extraction and consolidation workers send selected evidence to the configured Codex provider. [Review and consolidation guide](docs/review.md)

## License and credit

LoreGraph is available under the [MIT license](LICENSE). If you build something with LoreGraph, I’d appreciate a link back to this repository.
