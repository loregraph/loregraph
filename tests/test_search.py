import json
from uuid import uuid4

from loregraph.learnings.models import (
    EvidenceInput,
    LearningRef,
    LearningRelation,
    LearningScope,
    ModuleInput,
    RecalledConflict,
    RecalledLearning,
    RecallInput,
    RecallResult,
    RememberInput,
    RetireInput,
    RetrievalChannel,
    ReviseInput,
    SuppressedMatch,
    TopicInput,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.search import fit_budget, rank_candidates
from loregraph.learnings.store import LearningStore
from loregraph.learnings.topics import TopicStore


def candidate(guidance: str) -> RecalledLearning:
    return RecalledLearning(
        id=uuid4(), revision=1, guidance=guidance, evidence_id=uuid4(), matches=[]
    )


def test_rank_fusion_deduplicates_channels_and_budget_keeps_whole_guidance() -> None:
    first, second = (
        candidate("Keep database workers bounded."),
        candidate("Use shared UI components."),
    )
    rankings = {
        RetrievalChannel.KEYWORD: [(first.id, 2.0), (first.id, 1.0), (second.id, 0.3)],
        RetrievalChannel.VECTOR: [(first.id, 0.7)],
    }
    ranked = rank_candidates([first, second, first], rankings, explain=True)
    assert [item.id for item in ranked] == [first.id, second.id]
    assert len(ranked[0].retrieval) == 2
    one = RecallResult(files=(), learnings=[ranked[0]], suppressed=[])
    budget = len(one.context_json()) + 10
    result = fit_budget(
        RecallResult(files=(), learnings=ranked, suppressed=[]),
        RecallInput(query="database", max_chars=budget),
    )
    assert [item.guidance for item in result.learnings] == [first.guidance]
    assert result.omitted == 1
    assert len(result.context_json()) <= budget
    assert "\n" not in result.context_json()
    assert json.loads(result.context_json()) == result.model_dump(
        mode="json", exclude={"learnings": {"__all__": {"annotations"}}}
    )
    assert first.retrieval == []  # Ranking does not mutate the caller's records.

    # Tied graph scores must not cancel a clearer keyword match based on UUID order.
    for graph_order in ([first, second], [second, first]):
        tied = rank_candidates(
            [first, second],
            {
                RetrievalChannel.GRAPH: [(item.id, 2.0) for item in graph_order],
                RetrievalChannel.KEYWORD: [(second.id, 2.0), (first.id, 1.0)],
            },
            explain=True,
        )
        assert [item.id for item in tied] == [second.id, first.id]


def test_file_recall_ranks_narrow_modules_before_broad_modules(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        expected = None
        for name, pattern in (
            ("all-python", "src/**/*.py"),
            ("exports", "src/exports/**/*.py"),
        ):
            await ModuleStore(store.database).set(
                ModuleInput(name=name, patterns=(pattern,))
            )
            learning = await store.remember(
                RememberInput(
                    guidance=f"Guidance for {name}.",
                    evidence=EvidenceInput(
                        source_id=f"scope-rank:{name}",
                        text=f"Use the {name} convention.",
                    ),
                    scope=LearningScope(modules=(name,)),
                ),
                actor=None,
            )
            if name == "exports":
                expected = learning.id
        result = await store.recall(
            RecallInput(files=("src/exports/new_file.py",), limit=1)
        )
        assert [item.id for item in result.learnings] == [expected]
        assert result.omitted == 1

    run(scenario())


def test_hybrid_search_respects_scope_lifecycle_and_exceptions(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        topic = await TopicStore(store.database).add(TopicInput(name="Database"))
        base = await store.remember(
            RememberInput(
                guidance="Always use a transaction for database writes.",
                evidence=EvidenceInput(
                    source_id="search:base", text="Use transactions."
                ),
                topic_names=(topic.name,),
            ),
            actor=None,
        )
        exception = await store.remember(
            RememberInput(
                guidance="The migration runner already supplies a database transaction.",
                evidence=EvidenceInput(
                    source_id="search:exception",
                    text="Migrations already run in transactions.",
                ),
                scope=LearningScope(files=("db/migrate/change.py",)),
                exception_to=(LearningRef(learning_id=base.id, revision=1),),
            ),
            actor=None,
        )
        unrelated = await store.remember(
            RememberInput(
                guidance="Use the database transaction widget in the admin screen.",
                evidence=EvidenceInput(source_id="search:ui", text="Reuse the widget."),
                scope=LearningScope(files=("frontend/admin.ts",)),
                topic_names=(topic.name,),
            ),
            actor=None,
        )
        result = await store.recall(
            RecallInput(
                query="database transaction",
                files=("db/migrate/change.py",),
                topic_names=(topic.name,),
                explain=True,
            )
        )
        assert [item.id for item in result.learnings] == [exception.id]
        assert {match.channel for match in result.learnings[0].retrieval} == {
            RetrievalChannel.GRAPH,
            RetrievalChannel.KEYWORD,
            RetrievalChannel.VECTOR,
        }
        assert result.suppressed[0].learning.learning_id == base.id
        assert result.scope_checked
        assert len(result.context_json()) <= 6000
        by_topic = await store.recall(
            RecallInput(topic_names=(topic.name,), explain=True)
        )
        assert not by_topic.scope_checked
        assert {item.id for item in by_topic.learnings} == {base.id, unrelated.id}
        assert all(item.topics == (topic,) for item in by_topic.learnings)
        assert {
            match.channel for item in by_topic.learnings for match in item.retrieval
        } == {RetrievalChannel.TOPIC}

        scoped = await store.recall(
            RecallInput(
                files=("db/writes.py",), topic_names=(topic.name,), explain=True
            )
        )
        assert [item.id for item in scoped.learnings] == [base.id]
        assert {match.channel for match in scoped.learnings[0].retrieval} == {
            RetrievalChannel.GRAPH,
            RetrievalChannel.TOPIC,
        }
        # Here the task describes the general rule and only the exception may
        # appear on this file. Its own embedding supplies no task signal.
        async with store.database.session() as session:
            await (
                await session.run(
                    "MATCH (:Learning {id: $id})-[:HAS_REVISION]->(r) SET r.embedding = $vector",
                    id=str(exception.id),
                    vector=[0.0, 1.0] + [0.0] * 382,
                )
            ).consume()
        override = await store.recall(
            RecallInput(
                files=("db/migrate/change.py",),
                query="Make two writes commit together.",
            )
        )
        assert [item.id for item in override.learnings] == [exception.id]
        unscoped = await store.recall(
            RecallInput(query="database transaction", explain=True)
        )
        assert not unscoped.scope_checked
        assert {item.id for item in unscoped.learnings} == {
            base.id,
            exception.id,
            unrelated.id,
        }

        await store.revise(
            unrelated.id,
            ReviseInput(
                expected_revision=1,
                guidance="Use the new admin control.",
                evidence=EvidenceInput(
                    source_id="search:ui-v2", text="A new control is available."
                ),
                scope=LearningScope(files=("frontend/admin.ts",)),
            ),
            actor=None,
        )
        await store.retire(
            exception.id,
            RetireInput(expected_revision=1, reason="Migration convention changed."),
            actor=None,
        )
        result = await store.recall(
            RecallInput(query="database transaction", explain=True)
        )
        assert exception.id not in {item.id for item in result.learnings}
        assert all(
            item.revision == 2 for item in result.learnings if item.id == unrelated.id
        )
        async with store.database.session() as session:
            rows = await session.run("MATCH (r:SearchableRevision) RETURN r.id AS id")
            assert len(await rows.data()) == 2

    run(scenario())


def test_index_rebuild_restores_search_for_preexisting_guidance(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        saved = await store.remember(
            RememberInput(
                guidance="Preserve source evidence.",
                evidence=EvidenceInput(
                    source_id="search:legacy", text="Keep the original quote."
                ),
            ),
            actor=None,
        )
        async with store.database.session() as session:
            result = await session.run(
                "MATCH (r:LearningRevision) REMOVE r:SearchableRevision, r.embedding, r.embedding_model, r.search_text"
            )
            await result.consume()
        literal = await store.recall(
            RecallInput(query="source evidence", files=("guide.py",))
        )
        assert [item.id for item in literal.learnings] == [saved.id]
        assert await store.rebuild_index() == 1
        result = await store.recall(RecallInput(query="source evidence"))
        assert [item.id for item in result.learnings] == [saved.id]

    run(scenario())


def test_scoped_tasks_can_abstain_per_file_and_find_named_symbols(
    store: LearningStore, run
) -> None:
    async def scenario():
        topic = await TopicStore(store.database).add(TopicInput(name="Reporting"))
        await ModuleStore(store.database).set(
            ModuleInput(name="reports", patterns=("reports/**",))
        )
        report = await store.remember(
            RememberInput(
                guidance="Preserve the reports.REPORT_HEADER fields on export.",
                evidence=EvidenceInput(
                    source_id="reports", text="Keep the export header."
                ),
                scope=LearningScope(modules=("reports",)),
                topic_names=(topic.name,),
            ),
            actor=None,
        )
        job = await store.remember(
            RememberInput(
                guidance="Re-enqueue failed jobs.",
                evidence=EvidenceInput(source_id="jobs", text="Retry failed jobs."),
                scope=LearningScope(files=("jobs.py",)),
            ),
            actor=None,
        )
        # Keep the report a weak vector hit even when it shares words and a topic.
        async with store.database.session() as session:
            await (
                await session.run(
                    "MATCH (:Learning {id: $id})-[:HAS_REVISION]->(r) SET r.embedding = $vector",
                    id=str(report.id),
                    vector=[0.4, 0.9165] + [0.0] * 382,
                )
            ).consume()
        path = "reports/layout.css"
        request = RecallInput(
            files=(path,),
            query="Adjust the margin in the report panel.",
            topic_names=(topic.name,),
        )
        unrelated = await store.recall(request)
        assert (
            unrelated.scope_checked
            and unrelated.learnings == []
            and unrelated.omitted == 0
        )
        multiple = await store.recall(
            RecallInput(
                files=(path, "jobs.py"),
                query="Schedule another attempt after a failure.",
            )
        )
        assert [item.id for item in multiple.learnings] == [job.id]
        literal = await store.recall(
            RecallInput(
                files=(path,), query="Update the `reports.REPORT_HEADER` contract."
            )
        )
        assert [item.id for item in literal.learnings] == [report.id]
        browse = await store.recall(RecallInput(files=(path,)))
        assert [item.id for item in browse.learnings] == [report.id]

    run(scenario())


def test_explanations_use_only_the_budget_left_after_warnings_and_guidance() -> None:
    rule = candidate("Use bounded batches.")
    ref = LearningRef(learning_id=rule.id, revision=1)
    other = LearningRef(learning_id=uuid4(), revision=1)
    conflict = RecalledConflict(
        id=uuid4(),
        inputs=(ref, other),
        reason="Check batch size.",
        guidance=("Small batches.", "Large batches."),
    )
    explanation = SuppressedMatch(
        learning=other, file="jobs.py", relation=LearningRelation.SUPERSEDES, by=(ref,)
    )
    result = fit_budget(
        RecallResult(
            files=("jobs.py",),
            conflicts=[conflict],
            learnings=[rule],
            suppressed=[explanation] * 20,
        ),
        RecallInput(files=("jobs.py",), max_chars=4000),
    )
    assert result.conflicts == [conflict]
    assert result.learnings == [rule]
    assert 0 < result.omitted_explanations == 20 - len(result.suppressed)
    assert len(result.context_json()) <= 4000


def test_scoped_search_ranks_eligible_hits_before_truncating(
    store: LearningStore, run
) -> None:
    async def scenario():
        async def save(source, file, guidance):
            return await store.remember(
                RememberInput(
                    scope=LearningScope(files=(file,)),
                    guidance=guidance,
                    evidence=EvidenceInput(source_id=source, text=guidance),
                ),
                actor=None,
            )

        wanted = await save(
            "wanted", "a.py", "Select the quartz adapter for this path."
        )
        await save("fallback", "a.py", "Apply defaults.")
        for i in range(41):
            await save(f"unrelated:{i}", "b.py", "Quartz.")
        # All other embeddings are exact matches for the controlled query vector.
        async with store.database.session() as session:
            await (
                await session.run(
                    "MATCH (:Learning {id: $id})-[:HAS_REVISION]->(r) SET r.embedding = $vector",
                    id=str(wanted.id),
                    vector=[0.8, 0.6] + [0.0] * 382,
                )
            ).consume()
        result = await store.recall(
            RecallInput(files=("a.py",), query="quartz", limit=1, explain=True)
        )
        assert [item.id for item in result.learnings] == [wanted.id]
        assert {m.channel for m in result.learnings[0].retrieval} == {
            RetrievalChannel.GRAPH,
            RetrievalChannel.KEYWORD,
            RetrievalChannel.VECTOR,
        }

    run(scenario())
