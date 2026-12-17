from loregraph.learnings.models import (
    EvidenceInput,
    LearningRef,
    LearningScope,
    ModuleInput,
    RecallInput,
    RememberInput,
    RetireInput,
    ReviseInput,
    ScopeAnnotation,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.store import LearningStore


async def jobs_summary(store: LearningStore) -> tuple[list[str], str | None]:
    async with store.database.session() as session:
        row = await (
            await session.run(
                'MATCH (m:Module {id: "jobs"}) RETURN m.tags AS tags, m.risk_level AS risk'
            )
        ).single(strict=True)
    return row["tags"], row["risk"]


def test_annotations_recall_budget_scope_and_lifecycle(
    store: LearningStore, run, monkeypatch
) -> None:
    async def scenario():
        await ModuleStore(store.database).set(
            ModuleInput(name="jobs", patterns=("app/jobs/**/*.py",))
        )
        request = RememberInput(
            guidance="Avoid unbounded jobs queries.",
            evidence=EvidenceInput(
                source_id="risk:jobs",
                text="The jobs table is large; adding a job is fine.",
            ),
            annotations=(
                ScopeAnnotation(
                    scope=LearningScope(modules=("jobs",)),
                    tags=("high_volume",),
                    risk_level="high",
                    reason="The jobs table is large.",
                    applicability="Querying existing jobs.",
                    limitation="Adding a job is fine.",
                ),
            ),
        )
        learning = await store.remember(request, actor=None)
        await store.remember(
            RememberInput(
                guidance="Use blue icons.",
                evidence=EvidenceInput(source_id="risk:ui", text="Use blue icons."),
            ),
            actor=None,
        )
        result = await store.recall(
            RecallInput(
                files=("app/jobs/read.py",), query="blue icons", limit=1, max_chars=4000
            )
        )
        assert result.annotations[0].learning == LearningRef(
            learning_id=learning.id, revision=1
        )
        assert result.annotations[0].limitation == "Adding a job is fine."
        assert len(result.context_json()) <= 4000
        monkeypatch.setattr(
            store.embedder, "query", lambda text: [0.0, 1.0] + [0.0] * 382
        )
        unrelated = await store.recall(
            RecallInput(files=("app/jobs/read.py",), query="Update the license year.")
        )
        assert unrelated.learnings == []
        assert unrelated.annotations == result.annotations
        tiny = await store.recall(
            RecallInput(files=("app/jobs/read.py",), max_chars=512)
        )
        assert tiny.omitted_annotations == 1
        assert len(tiny.context_json()) <= 512
        assert not await store.annotations(("app/ui/read.py",))
        assert await jobs_summary(store) == (["high_volume"], "high")
        revised = await store.revise(
            learning.id,
            ReviseInput(
                expected_revision=1, **request.model_dump(exclude={"annotations"})
            ),
            actor=None,
        )
        assert revised.revisions[0].annotations == request.annotations
        assert not await store.annotations(("app/jobs/read.py",))
        assert await jobs_summary(store) == ([], None)
        await store.revise(
            learning.id,
            ReviseInput(expected_revision=2, **request.model_dump()),
            actor=None,
        )
        assert await jobs_summary(store) == (["high_volume"], "high")
        await store.remember(
            RememberInput(
                guidance="Page through jobs queries.",
                evidence=EvidenceInput(
                    source_id="risk:jobs:replacement", text="Page through jobs queries."
                ),
                supersedes=(LearningRef(learning_id=learning.id, revision=3),),
            ),
            actor=None,
        )
        assert await jobs_summary(store) == ([], None)
        await store.retire(
            learning.id,
            RetireInput(expected_revision=3, reason="No longer applies."),
            actor=None,
        )
        assert not await store.annotations(("app/jobs/read.py",))

    run(scenario())


def test_annotations_respect_per_file_exceptions(store: LearningStore, run) -> None:
    async def scenario():
        base = await store.remember(
            RememberInput(
                guidance="Check migration compatibility.",
                evidence=EvidenceInput(
                    source_id="risk:base", text="Check compatibility."
                ),
                annotations=(
                    ScopeAnnotation(
                        scope=LearningScope(files=("db/a.py", "db/b.py")),
                        tags=("compatibility_boundary",),
                        reason="Shared schema.",
                        applicability="Changing a deployed table.",
                    ),
                ),
            ),
            actor=None,
        )
        await store.remember(
            RememberInput(
                guidance="This table has not been deployed.",
                evidence=EvidenceInput(
                    source_id="risk:exception", text="This table is new."
                ),
                scope=LearningScope(files=("db/a.py",)),
                exception_to=(LearningRef(learning_id=base.id, revision=1),),
            ),
            actor=None,
        )
        result = await store.annotations(("db/a.py", "db/b.py"))
        assert len(result) == 1
        assert [m.file for m in result[0].matches] == ["db/b.py"]

    run(scenario())
