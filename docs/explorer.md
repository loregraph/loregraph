# Use the learning explorer

Browse rules and their evidence, follow graph connections and review proposed changes. The screenshots use fictional checkout feedback.

## Install from a wheel

With Python 3.13 or later and a LoreGraph wheel, install the `web` extra in a virtual environment. Substitute the path to your wheel and the environment file for your repository’s [initialized Neo4j database](database.md#local-setup).

```sh
uv venv --python 3.13
. .venv/bin/activate
uv pip install '/path/to/loregraph-0.2.0-py3-none-any.whl[web]'
loregraph explorer --env-file /path/to/project-memory.env
```

Open [the explorer](http://127.0.0.1:8502). The wheel includes the built interface, so it can run from any directory without Node.js. The same files serve `loregraph review` and `loregraph auth serve`. [Build a wheel from source](development.md#build-a-wheel)

## Explore learnings and review changes

When developing from a checkout, build the React explorer with Node 22.12 or later, then start it.

```sh
npm --prefix web/explorer ci
npm --prefix web/explorer run build
uv run --extra web loregraph explorer
```

Open [the learning explorer](http://127.0.0.1:8502). Use `--env-file` to choose
the repository's local Neo4j configuration, or `--port` to change the loopback
port. `loregraph review` opens the same app. Python serves the compiled assets
and API from one process. Node is only needed for the build. The explorer uses
a light or dark theme to match your system appearance.

For a shared repository, run `loregraph auth serve` from the environment with the web extra. Members open the project base URL
(for example, `https://loregraph.example.com/projects/billing/` on a multi-project host)
and sign in. Both commands accept `--assets /path/to/dist` when the build is
outside the checkout.

- **Learnings** searches active guidance, conditions, reasons, and limits
  using recall's full-text index and matches exact topic names. Browse without a
  search term to see retired and superseded rules. Filter by exact file scope,
  module, topic, risk, scope tag, lifecycle, audience or creator. **All audiences**
  includes everyone's preferences. Choose **Shared** for team guidance or **My
  preferences** for your own. To see a teammate's preferences, select **Personal
  preferences** and their name under **Creator**. Choose **Unknown** for older
  learnings without attribution. Only the creator can edit a preference's topics.
- Open a learning to read its guidance and evidence. **Related** lists the
  selected revision's files, modules, scope assessments, and linked learnings.
  Click a file or module to find other learnings connected to it. **Copy link**
  pins the revision. On desktop, scroll the results and learning detail
  independently.

  ![Learnings: six checkout and payment rules beside the selected receipt rule, with its condition, reason, module, topic and the review quote it came from](images/learning-and-evidence.png)

- **Graph** shows all saved learning revisions, evidence, files, modules, and
  topics in one interactive view. Historical, retired, and superseded revisions
  appear here alongside searchable ones. Select a node to see its connections,
  scope tags, topics, and recorded author or evidence submitter where applicable.
  Toggle node types and relationships to narrow the view. Find a node by name or
  guidance, or choose **Open in graph** to start from a specific revision. Use
  **Fit view** to frame the visible graph. Zoom in to read short node labels.
  The browser positions nodes using the links between them and leaves space
  between nearby dots.
  [**Query with Cypher**](#query-the-graph) opens the read-only query editor.

  ![Graph: the selected receipt rule linked to its review, module and topic, among other rules, files and evidence, with a legend of node colors](images/repository-graph.png)

- **Review queue** shows pending extraction proposals and consolidations.
  You see shared items and your own personal items. For a new learning you
  submitted, use **Edit proposal** to correct the audience before acceptance.
  A link to someone else's personal review opens read-only.
  Open a consolidation to compare **Candidate A** and **Candidate B** with the
  **Proposed result**. Each card explains what would change and links to the
  pinned rule and its evidence. **Edit wording** saves a draft before approval. **Accept**
  and **Dismiss** apply to the version you read. If the version changed,
  reload and review the updated wording. After you decide, a note above the
  decision says what changed and links to the resulting learning, if any.

  If neither rule gives reusable advice, choose **Retire both**, explain why
  and select **Save draft**. Check that A and B both say **Proposed for retirement**.
  Select **Accept retirement of both** to remove them from recall together.
  If the worker already proposed retiring both, you can go straight to that
  step. The graph keeps the evidence and history of both rules.

  When a rule is retired, revised or replaced, other comparisons involving
  that revision leave the queue. An old link still opens the comparison
  for inspection. Refresh the queue to see decisions made in another tab.

  ![Review queue: the receipt and shipping rules side by side, the proposed merged rule with both review quotes, and the Accept and Dismiss buttons](images/review-a-proposed-merge.png)

- **History** separates automatic keeps, accepted changes, and dismissed
  proposals. It shows 25 learning pairs at a time, with the latest
  comparison first and earlier comparisons available in the same card.

  ![History: a dismissed proposal to merge the receipt and delivery-key rules, with the reviewer's note explaining why both rules stay](images/consolidation-history.png)

Workers populate the queue separately. Refresh to load their latest work.

If a link points to a screen, learning, revision or review that doesn't exist,
the explorer says so and offers a way back. When a request fails, the last
results stay on screen with the error and a **Try again** button. If a screen
stops working, the masthead stays usable and **Reload page** restores it.
Browsers that open a missing address get a styled 404 page. API paths under
`/api/` and `/mcp` still answer with JSON errors.
If you change a Python API model, regenerate the frontend types with
`npm --prefix web/explorer run types:generate` before rebuilding.

### Query the graph

In **Graph**, select **Query with Cypher** to expand the editor. Run the example
to see which learnings apply to modules, or try this query to see the evidence
behind up to 25 revisions:

```cypher
MATCH (e:Evidence)-[link:SUPPORTS]->(r:LearningRevision)
RETURN e, link, r
LIMIT 25
```

Return nodes, relationships, or paths to draw them. Use `LIMIT` to keep results
within 5,000 rows. Closing the editor keeps your draft. An error leaves the
current graph in view. Select **Show full graph** to clear a result.

On a **shared project**, the browser runs a [read-only subset of openCypher](https://www.npmjs.com/package/@arqlet/query)
on the full graph loaded for that project. Each query starts from that graph,
even after a previous query. Reload the page to pick up changes. Queries can
use `LearningRevision`, `Evidence`, `File`, `Module`, and `Topic` nodes and the
relationships shown in the explorer. Every node has a `label` and an `id` in
`kind/id` form. You can also filter by `guidance`, `number`, and `learning_id`
on revisions, `source_id` on evidence, `path` on files, and `name` on modules
and topics.

The **local explorer** sends read-only Cypher to Neo4j and uses the
[database schema](database.md#local-setup). Use Neo4j Browser for tables or query plans.

### Organize learnings by topic

Topics group learnings about the same subject across files and modules. Each
repository maintains its own optional list. A person or an agent with CLI
access on the database host can add an entry explicitly. Run `schema init` once
when upgrading an existing graph to add the topic constraints.

```sh
uv run loregraph schema init
uv run loregraph topic add "Authorization" --description "Permission checks and access decisions."
uv run loregraph topic list
```

Open a learning and choose **Related → Topics → Edit topics** to assign existing
topics. Click a topic to browse all learnings about it, or combine the **Topic**
filter with file, module, or risk filters. In **Graph**, a topic connects to the
current revision of each learning through an `ABOUT` edge. Topic assignments
stay with the learning across revisions. The MCP schemas list the current topic
names as enum choices. `topics` also shows their descriptions. Select existing
names in `remember.request.topic_names`. An ordinary revision keeps the topics.
To reclassify while revising, use `topic_assignment` with the names you inspected
and the new list. Topic creation stays a separate trusted-host action. Refresh
the tool list or reconnect an agent whose client caches the schema.

```sh
uv run loregraph recall --topic "Authorization" --explain
uv run loregraph recall path/to/controller.rb --query "Change endpoint access" --topic "Authorization"
```

Topic-only recall follows topic links to current guidance and reports
`scope_checked: false`. Add files to check exact and module scopes and apply
exceptions. With files or task text, selected topics help rank results while
other relevant guidance remains eligible. Recalled learnings show their
assigned topics. Use `remember --topic` or `remember-json` to save with topics,
and `revise-json` to submit a revision with a topic assignment.
