from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from test_consolidation import ControlledConsolidator, pair
from test_proposals import ControlledExtractor

from loregraph.actors import Actor, ActorKind
from loregraph.consolidation.store import ConsolidationStore
from loregraph.learnings.models import (
    EvidenceInput,
    LearningRef,
    LearningScope,
    ModuleInput,
    RememberInput,
    RetireInput,
    ReviseInput,
    ScopeAnnotation,
    TopicInput,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.store import LearningStore
from loregraph.learnings.topics import TopicStore
from loregraph.proposals.models import ExtractionResult, ProposalAction, ProposalContent
from loregraph.proposals.store import ProposalStore
from loregraph.reviews import ReviewStatus
from loregraph.web import create_web_app

ORIGIN = "http://127.0.0.1:8502"


def local_client(store):
    app = create_web_app(store, port=8502)
    return AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN)


def test_browse_annotations_and_follow_pinned_connections(
    store: LearningStore, run
) -> None:
    async def scenario() -> None:
        actor = Actor(id=uuid4(), kind=ActorKind.LOCAL, name="Ana")
        await ModuleStore(store.database).set(
            ModuleInput(name="database", patterns=("src/db/**",))
        )
        base = await store.remember(
            RememberInput(
                guidance="Keep network calls outside of database transactions.",
                evidence=EvidenceInput(
                    source_id="test:base",
                    text="Avoid the slow network.",
                    files=("src/db/connection.py",),
                ),
                annotations=(
                    ScopeAnnotation(
                        scope=LearningScope(modules=("database",)),
                        risk_level="high",
                        tags=("concurrency_sensitive",),
                        reason="Resource contention.",
                        applicability="When an open transaction holds locks.",
                    ),
                ),
            ),
            actor=actor,
        )
        exception = await store.remember(
            RememberInput(
                guidance="This local test can use its in-memory stand-in.",
                evidence=EvidenceInput(
                    source_id="test:exception", text="Run it in memory."
                ),
                scope=LearningScope(files=("tests/example.py",), modules=("database",)),
                exception_to=(LearningRef(learning_id=base.id, revision=1),),
            ),
            actor=None,
        )
        async with local_client(store) as client:
            assert (await client.get("/api/explorer/actors")).json() == [
                actor.model_dump(mode="json")
            ]
            known = await client.get(
                "/api/explorer/learnings", params={"creator": str(actor.id)}
            )
            assert [item["id"] for item in known.json()["items"]] == [str(base.id)]
            unknown = await client.get(
                "/api/explorer/learnings", params={"creator": "unknown"}
            )
            assert [item["id"] for item in unknown.json()["items"]] == [
                str(exception.id)
            ]
            results = await client.get(
                "/api/explorer/learnings",
                params={
                    "q": "network missingword",
                    "module": "database",
                    "risk": "high",
                },
            )
            assert results.status_code == 200, results.text
            assert [item["id"] for item in results.json()["items"]] == [str(base.id)]

            graph = await client.get(
                "/api/explorer/graph",
                params={"kind": "revision", "identifier": str(base.id), "revision": 1},
            )
            assert graph.status_code == 200, graph.text
            assert graph.json()["details"] == {
                "attributed_to": str(actor.id),
                "tags": ["concurrency_sensitive"],
                "topics": [],
            }
            neighbors = graph.json()["neighbors"]
            assert any(
                edge["incoming"]
                and edge["relation"] == "EXCEPTION_TO"
                and edge["node"]["ref"]["learning_id"] == str(exception.id)
                for edge in neighbors
            )
            assert any(
                edge["incoming"]
                and edge["relation"] == "SUPPORTS"
                and edge["node"]["label"] == "test:base"
                for edge in neighbors
            )
            assert any(
                not edge["incoming"]
                and edge["relation"] == "ANNOTATES"
                and edge["node"]["label"] == "database"
                for edge in neighbors
            )
            network = await client.get("/api/explorer/graph/network")
            assert network.status_code == 200, network.text
            graph_data = network.json()
            revisions = {
                node["ref"]["learning_id"]: f"revision/{node['id']}"
                for node in graph_data["nodes"]
                if node["kind"] == "revision"
            }
            assert set(revisions) == {str(base.id), str(exception.id)}
            edges = {
                (item["source"], item["relation"], item["target"])
                for item in graph_data["relationships"]
            }
            assert (revisions[str(base.id)], "ANNOTATES", "module/database") in edges
            assert (
                revisions[str(exception.id)],
                "EXCEPTION_TO",
                revisions[str(base.id)],
            ) in edges
            assert any(
                source.startswith("evidence/")
                and relation == "REFERENCES"
                and target == "file/src/db/connection.py"
                for source, relation, target in edges
            )
            assert len(edges) == len(graph_data["relationships"])
            module_graph = await client.get(
                "/api/explorer/graph",
                params={"kind": "module", "identifier": "database"},
            )
            assert module_graph.status_code == 200, module_graph.text
            assert module_graph.json()["details"]["tags"] == ["concurrency_sensitive"]
            assert {
                edge["node"]["ref"]["learning_id"]: edge["relation"]
                for edge in module_graph.json()["neighbors"]
            } == {str(base.id): "ANNOTATES", str(exception.id): "APPLIES_TO"}

            detail = await client.get(f"/api/explorer/learnings/{base.id}")
            assert detail.status_code == 200
            assert detail.json()["created_by"] == str(actor.id)
            revision = detail.json()["revisions"][0]
            assert revision["created_by"] == str(actor.id)
            assert revision["citations"][0]["evidence"]["submitted_by"] == str(actor.id)
            evidence_graph = await client.get(
                "/api/explorer/graph",
                params={
                    "kind": "evidence",
                    "identifier": str(base.revisions[0].evidence.id),
                },
            )
            assert evidence_graph.json()["details"]["attributed_to"] == str(actor.id)

            await store.retire(
                base.id,
                RetireInput(expected_revision=1, reason="This rule has been retired."),
                actor=actor,
            )
            all_matches = await client.get(
                "/api/explorer/learnings", params={"q": "network", "status": "all"}
            )
            assert all_matches.json()["items"] == []
            archived = await client.get(
                "/api/explorer/learnings", params={"status": "retired"}
            )
            assert [item["id"] for item in archived.json()["items"]] == [str(base.id)]
            network_after_retirement = await client.get("/api/explorer/graph/network")
            assert network_after_retirement.status_code == 200
            assert any(
                node["ref"] == {"learning_id": str(base.id), "revision": 1}
                for node in network_after_retirement.json()["nodes"]
            )

    run(scenario())


def test_topics_connect_learnings_without_revising_them(
    store: LearningStore, run
) -> None:
    async def scenario() -> None:
        topics = TopicStore(store.database)
        auth = await topics.add(TopicInput(name="Authorization"))
        endpoints = await topics.add(TopicInput(name="API endpoints"))
        assert await topics.add(TopicInput(name=" api  ENDPOINTS ")) == endpoints
        learning = await store.remember(
            RememberInput(
                guidance="Check permissions inside controller actions.",
                evidence=EvidenceInput(
                    source_id="test:topics", text="Check permissions."
                ),
                scope=LearningScope(files=("controllers/tasks.py",)),
            ),
            actor=None,
        )
        learning_id = str(learning.id)
        url = f"/api/explorer/learnings/{learning_id}/topics"
        ids = [str(auth.id), str(endpoints.id)]
        names = [auth.name, endpoints.name]
        headers = {"Origin": ORIGIN}

        async with local_client(store) as client:
            catalog = await client.get("/api/explorer/topics")
            assert [item["name"] for item in catalog.json()] == [
                "API endpoints",
                "Authorization",
            ]
            assigned = await client.put(
                url,
                headers=headers,
                json={"expected_topic_names": [], "topic_names": names},
            )
            assert assigned.status_code == 200, assigned.text
            detail = (await client.get(f"/api/explorer/learnings/{learning_id}")).json()
            assert {item["id"] for item in detail["topics"]} == set(ids)
            assert [rule["number"] for rule in detail["revisions"]] == [1]

            filters = {"q": "AUTHORIZATION", "file": "controllers/tasks.py"}
            matches = await client.get("/api/explorer/learnings", params=filters)
            assert [item["id"] for item in matches.json()["items"]] == [learning_id]
            excluded = await client.get(
                "/api/explorer/learnings", params={**filters, "topic": str(uuid4())}
            )
            assert excluded.json()["items"] == []

            network = (await client.get("/api/explorer/graph/network")).json()
            node = next(node for node in network["nodes"] if node["kind"] == "revision")
            assert {
                "source": f"revision/{node['id']}",
                "relation": "ABOUT",
                "target": f"topic/{auth.id}",
            } in network["relationships"]
            graph = await client.get(
                "/api/explorer/graph",
                params={"kind": "topic", "identifier": str(auth.id)},
            )
            assert graph.json()["neighbors"] == [
                {"incoming": True, "relation": "ABOUT", "node": node}
            ]

            stale = await client.put(
                url,
                headers=headers,
                json={"expected_topic_names": [], "topic_names": []},
            )
            assert stale.status_code == 409
            revised = await store.revise(
                learning.id,
                ReviseInput(
                    expected_revision=1,
                    guidance="Check permissions before running controller actions.",
                    evidence=EvidenceInput(
                        source_id="test:topics", text="Check permissions."
                    ),
                    scope=LearningScope(files=("controllers/tasks.py",)),
                ),
                actor=None,
            )
            assert {str(topic.id) for topic in revised.topics} == set(ids)
            historical = await client.get(
                "/api/explorer/graph",
                params={"kind": "revision", "identifier": learning_id, "revision": 1},
            )
            assert {
                item["id"] for item in historical.json()["details"]["topics"]
            } == set(ids)
            query = await client.post(
                "/api/explorer/graph/query",
                headers=headers,
                json={
                    "statement": """
                    MATCH (r:LearningRevision)<-[:HAS_REVISION]-(l:Learning)-[:ABOUT]->(t:Topic {key: 'authorization'})
                    WHERE r.number = l.current_revision
                    RETURN r, t
                """
                },
            )
            assert query.status_code == 200, query.text
            assert query.json()["relationships"] == [
                {
                    "source": f"revision/{revised.revisions[-1].id}",
                    "relation": "ABOUT",
                    "target": f"topic/{auth.id}",
                }
            ]
            cleared = await client.put(
                url,
                headers=headers,
                json={"expected_topic_names": names, "topic_names": []},
            )
            assert cleared.json() == []
            matches = await client.get("/api/explorer/learnings", params=filters)
            assert matches.json()["items"] == []

    run(scenario())


def test_history_groups_comparisons_of_the_same_learnings(
    store: LearningStore, run
) -> None:
    async def scenario() -> None:
        first, _ = await pair(store)
        keeper = ConsolidationStore(
            store.database, ControlledConsolidator(), store.embedder
        )
        old = await keeper.process((await keeper.scan())[0])
        await store.revise(
            first.id,
            ReviseInput(
                expected_revision=1,
                guidance="Use background jobs for database work.",
                evidence=EvidenceInput(
                    source_id="history:revision", text="Use background jobs."
                ),
            ),
            actor=None,
        )
        latest = await keeper.process((await keeper.scan())[0])

        async with local_client(store) as client:
            response = await client.get("/api/explorer/history")
            assert response.status_code == 200, response.text
            page = response.json()
            assert len(page["pairs"]) == 1
            assert page["pairs"][0]["latest"]["id"] == str(latest.id)
            assert [comparison["id"] for comparison in page["pairs"][0]["earlier"]] == [
                str(old.id)
            ]
            assert page["next_offset"] is None

    run(scenario())


def test_retiring_both_removes_overlapping_reviews_and_worker_jobs(
    store: LearningStore, run
) -> None:
    async def scenario() -> None:
        await pair(store)
        await store.remember(
            RememberInput(
                guidance="Use jobs for database work.",
                evidence=EvidenceInput(source_id="third", text="Use a job here."),
            ),
            actor=None,
        )
        comparisons = ConsolidationStore(
            store.database, ControlledConsolidator("merge"), store.embedder
        )
        first, second, queued = await comparisons.scan()
        item = await comparisons.process(first)
        other = await comparisons.process(second)
        path = f"/api/explorer/consolidations/{first}"
        headers = {"Origin": ORIGIN}
        async with local_client(store) as client:
            draft = await client.put(
                path,
                headers=headers,
                json={
                    "expected_version": item.version,
                    "decision": {
                        "action": "retire",
                        "retire_targets": item.model_dump(mode="json")["inputs"],
                        "reason": "Both describe a single task.",
                    },
                },
            )
            assert draft.json()["original_decision"]["action"] == "merge"
            assert len((await client.get("/api/explorer/reviews")).json()["items"]) == 2
            assert await comparisons.next_job() == queued

            accepted = await client.post(
                path + "/decision?accept=true",
                headers=headers,
                json={
                    "expected_version": draft.json()["version"],
                    "reason": "Reviewed.",
                },
            )
            assert accepted.status_code == 200, accepted.text
            assert (await client.get("/api/explorer/reviews")).json()["items"] == []
            assert await comparisons.list(ReviewStatus.PENDING) == []
            assert await comparisons.next_job() is None
            assert len(await store.list_active()) == 1
            outdated = await comparisons.inspect(second)
            assert not outdated.inputs_current
            assert outdated.decision == other.decision
            assert [c.id for c in await comparisons.list(ReviewStatus.ACCEPTED)] == [
                first
            ]

    run(scenario())


def test_local_cypher_projects_relationships_and_rejects_writes(
    store: LearningStore, run
) -> None:
    async def scenario() -> None:
        await ModuleStore(store.database).set(
            ModuleInput(name="database", patterns=("src/db/**",))
        )
        learning = await store.remember(
            RememberInput(
                guidance="Keep database transactions short.",
                scope=LearningScope(modules=("database",)),
                evidence=EvidenceInput(source_id="cypher:test", text="Keep it short."),
            ),
            actor=None,
        )
        path = "/api/explorer/graph/query"
        statement = "MATCH (:LearningRevision)-[r:APPLIES_TO]->(:Module) RETURN r"
        async with local_client(store) as client:
            refused = await client.post(path, json={"statement": statement})
            assert refused.status_code == 403
            response = await client.post(
                path, json={"statement": statement}, headers={"Origin": ORIGIN}
            )
            assert response.status_code == 200, response.text
            result = response.json()
            assert {item["kind"] for item in result["nodes"]} == {"revision", "module"}
            assert result["relationships"] == [
                {
                    "source": f"revision/{learning.revisions[0].id}",
                    "target": "module/database",
                    "relation": "APPLIES_TO",
                }
            ]
            write = await client.post(
                path,
                json={"statement": "MATCH (m:Module) SET m.id = 'renamed' RETURN m"},
                headers={"Origin": ORIGIN},
            )
            assert write.status_code == 400
            assert write.json()["detail"] == "Use a read-only Cypher query."
            assert (await client.get("/api/explorer/modules")).json()[0][
                "name"
            ] == "database"

    run(scenario())


def test_review_queue_rejects_cross_origin_and_stale_decisions(
    store: LearningStore, run
) -> None:
    async def scenario() -> None:
        first, second = await pair(store)
        comparisons = ConsolidationStore(
            store.database, ControlledConsolidator("retire"), store.embedder
        )
        comparison = await comparisons.process((await comparisons.scan())[0])
        evidence = EvidenceInput(
            source_id="test:source", text="Run database batches in small jobs."
        )
        extractor = ControlledExtractor(
            ExtractionResult(
                proposals=[
                    ProposalContent(
                        action=ProposalAction.REVISE,
                        target=LearningRef(learning_id=first.id, revision=1),
                        guidance=evidence.text,
                        quote=evidence.text,
                    )
                ]
            )
        )
        proposals = ProposalStore(store.database, extractor, store.embedder)
        job = await proposals.enqueue(evidence, actor=None)
        await proposals.process(job.id)
        proposal = (await proposals.list())[0]

        async with local_client(store) as client:
            pending = await client.get("/api/explorer/reviews")
            assert pending.status_code == 200, pending.text
            assert {(row["kind"], row["id"]) for row in pending.json()["items"]} == {
                ("proposal", str(proposal.id)),
                ("consolidation", str(comparison.id)),
            }
            related = await client.get(
                "/api/explorer/reviews",
                params={"learning_id": str(first.id)},
            )
            assert {row["id"] for row in related.json()["items"]} == {
                str(proposal.id),
                str(comparison.id),
            }

            # Give the queue a full page of older, unrelated proposals.
            async with store.database.session() as session:
                result = await session.run(
                    "UNWIND range(1, 25) AS number "
                    "CREATE (:Proposal {id: randomUUID(), status: $status, "
                    "payload: $payload, created_at: datetime({epochSeconds: number})})",
                    status=ReviewStatus.PENDING.value,
                    payload=ProposalContent(
                        guidance="Other rule", quote="Other rule"
                    ).model_dump_json(),
                )
                await result.consume()
            first_page = (await client.get("/api/explorer/reviews")).json()
            assert len(first_page["items"]) == 25
            second_page = (
                await client.get(
                    "/api/explorer/reviews",
                    params={"offset": first_page["next_offset"]},
                )
            ).json()
            assert {row["id"] for row in second_page["items"]} == {
                str(proposal.id),
                str(comparison.id),
            }
            assert second_page["next_offset"] is None
            related = await client.get(
                "/api/explorer/reviews", params={"learning_id": str(second.id)}
            )
            assert [row["id"] for row in related.json()["items"]] == [
                str(comparison.id)
            ]
            path = f"/api/explorer/consolidations/{comparison.id}/decision?accept=false"
            review = {
                "expected_version": comparison.version,
                "reason": "Keep the evidence.",
            }
            rejected = await client.post(
                path, json=review, headers={"Origin": "http://invalid.test"}
            )
            assert rejected.status_code == 403
            decided = await client.post(path, json=review, headers={"Origin": ORIGIN})
            assert decided.status_code == 200, decided.text
            stale = await client.post(
                path,
                json={**review, "reason": "Another review."},
                headers={"Origin": ORIGIN},
            )
            assert stale.status_code == 409
            await store.remember(
                RememberInput(
                    guidance="Run database jobs during off-peak hours.",
                    evidence=EvidenceInput(
                        source_id="test:off-peak", text="Schedule jobs off peak."
                    ),
                ),
                actor=None,
            )
            keeper = ConsolidationStore(
                store.database, ControlledConsolidator(), store.embedder
            )
            automatic = await keeper.process((await keeper.scan())[0])
            pending = (
                await client.get(
                    "/api/explorer/reviews", params={"learning_id": str(second.id)}
                )
            ).json()
            assert pending["items"] == []
            kept = await client.get("/api/explorer/history")
            assert kept.status_code == 200, kept.text
            assert [pair["latest"]["id"] for pair in kept.json()["pairs"]] == [
                str(automatic.id)
            ]
            dismissed = await client.get(
                "/api/explorer/history", params={"outcome": "dismissed"}
            )
            assert dismissed.status_code == 200, dismissed.text
            assert [pair["latest"]["id"] for pair in dismissed.json()["pairs"]] == [
                str(comparison.id)
            ]

    run(scenario())


def test_browsers_get_pages_for_missing_paths_and_wrong_hosts(
    store: LearningStore, run
) -> None:
    page = {"Accept": "text/html"}
    elsewhere = {**page, "Host": "localhost:8502"}

    async def scenario() -> None:
        async with local_client(store) as client:
            missing = await client.get("/no-such-page", headers=page)
            assert missing.status_code == 404
            assert "Page not found" in missing.text
            api = await client.get("/api/no-such-page", headers=page)
            assert api.json() == {"detail": "Not Found"}

            moved = await client.get("/no-such-page?a=1", headers=elsewhere)
            assert moved.status_code == 400
            assert f'href="{ORIGIN}/no-such-page?a=1"' in moved.text
            assert (
                await client.get("/pages.css", headers=elsewhere)
            ).status_code == 200
            refused = await client.get("/", headers={"Host": "localhost:8502"})
            assert refused.json() == {"detail": "Use the configured LoreGraph URL."}

    run(scenario())
