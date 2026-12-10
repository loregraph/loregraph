from uuid import uuid4

import pytest

from loregraph.errors import LearningConflict, LearningNotFound
from loregraph.learnings.models import (
    EvidenceInput,
    LearningStatus,
    RememberInput,
    RetireInput,
    ReviseInput,
    TopicAssignment,
    TopicInput,
)
from loregraph.learnings.store import LearningStore
from loregraph.learnings.topics import TopicStore


def test_remember_is_idempotent_and_rejects_changed_submissions(
    store: LearningStore, run, submission: RememberInput
) -> None:
    async def scenario() -> None:
        saved = await store.remember(submission, actor=None)
        assert await store.remember(submission, actor=None) == saved
        assert await LearningStore(store.database).inspect(saved.id) == saved
        assert saved.revisions[0].evidence.text == submission.evidence.text
        assert len(await store.list_active()) == 1
        for changed in (
            submission.model_copy(update={"guidance": "Different guidance"}),
            submission.model_copy(update={"rationale": "Different rationale"}),
            submission.model_copy(
                update={
                    "evidence": submission.evidence.model_copy(
                        update={"text": "Changed text"}
                    )
                }
            ),
        ):
            with pytest.raises(LearningConflict):
                await store.remember(changed, actor=None)
        assert await store.inspect(saved.id) == saved

    run(scenario())


def test_topic_selection_is_catalog_checked_and_preserved_on_retries(
    store: LearningStore, run, submission: RememberInput
) -> None:
    async def scenario() -> None:
        catalog = TopicStore(store.database)
        database = await catalog.add(TopicInput(name="Database"))
        testing = await catalog.add(TopicInput(name="Testing"))
        with pytest.raises(LearningNotFound, match="Unknown topics: database"):
            await store.remember(
                submission.model_copy(update={"topic_names": ("database",)}), actor=None
            )
        assert await store.list_active() == []

        original_request = submission.model_copy(
            update={"topic_names": (database.name,)}
        )
        original = await store.remember(original_request, actor=None)
        assert original.topics == (database,)

        edit = ReviseInput(
            expected_revision=1,
            guidance="Use separate processes for concurrency tests.",
            evidence=EvidenceInput(
                source_id="test:reclassify", text="Use separate processes."
            ),
            topic_assignment=TopicAssignment(
                expected_topic_names=(), topic_names=(testing.name,)
            ),
        )
        with pytest.raises(LearningConflict, match="topics changed"):
            await store.revise(original.id, edit, actor=None)
        assert await store.inspect(original.id) == original

        edit = edit.model_copy(
            update={
                "topic_assignment": TopicAssignment(
                    expected_topic_names=(database.name,),
                    topic_names=(testing.name,),
                )
            }
        )
        revised = await store.revise(original.id, edit, actor=None)
        assert revised.current_revision == 2
        assert revised.topics == (testing,)
        assert await store.remember(original_request, actor=None) == revised
        await store.assign_topics(
            original.id,
            TopicAssignment(
                expected_topic_names=(testing.name,),
                topic_names=(),
            ),
        )
        assert (await store.revise(original.id, edit, actor=None)).topics == ()

    run(scenario())


def test_revisions_and_retirement_preserve_history_and_control_active_guidance(
    store: LearningStore, run, submission: RememberInput
) -> None:
    async def scenario() -> None:
        original = await store.remember(submission, actor=None)
        edit = ReviseInput(
            expected_revision=1,
            guidance="Use separate processes when tests need real database concurrency.",
            evidence=EvidenceInput(
                source_id="fixture:review:2:comment:1",
                text="Tests need separate processes, each with its own connection pool.",
            ),
        )
        revised = await store.revise(original.id, edit, actor=None)
        assert revised.id == original.id
        assert revised.current_revision == 2
        assert revised.revisions[0] == original.revisions[0]
        assert revised.revisions[1].guidance == edit.guidance
        assert revised.revisions[1].evidence.text == edit.evidence.text
        assert await store.revise(original.id, edit, actor=None) == revised
        assert await store.remember(submission, actor=None) == revised
        active = await store.list_active()
        assert [(item.id, item.revision, item.guidance) for item in active] == [
            (original.id, 2, edit.guidance)
        ]
        with pytest.raises(LearningConflict):
            await store.revise(
                original.id,
                edit.model_copy(update={"guidance": "Stale edit"}),
                actor=None,
            )
        with pytest.raises(LearningConflict):
            await store.retire(
                original.id,
                RetireInput(expected_revision=1, reason="Stale retirement"),
                actor=None,
            )
        assert await store.inspect(original.id) == revised

        retirement = RetireInput(
            expected_revision=2, reason="The concurrency approach changed."
        )
        retired = await store.retire(original.id, retirement, actor=None)
        assert retired.status == LearningStatus.RETIRED
        assert retired.revisions == revised.revisions
        assert retired.retired_at is not None
        assert retired.retirement_reason == retirement.reason
        assert await store.list_active() == []
        assert await store.retire(original.id, retirement, actor=None) == retired
        assert await store.remember(submission, actor=None) == retired
        assert await store.revise(original.id, edit, actor=None) == retired
        with pytest.raises(LearningConflict):
            await store.revise(
                original.id,
                edit.model_copy(update={"expected_revision": 2}),
                actor=None,
            )
        with pytest.raises(LearningConflict):
            await store.retire(
                original.id,
                retirement.model_copy(update={"reason": "Changed reason"}),
                actor=None,
            )
        assert await store.inspect(original.id) == retired

    run(scenario())


def test_evidence_conflicts_roll_back_the_whole_operation(
    store: LearningStore, run, submission: RememberInput
) -> None:
    async def scenario() -> None:
        original = await store.remember(submission, actor=None)
        with pytest.raises(LearningConflict):
            await store.revise(
                original.id,
                ReviseInput(
                    expected_revision=1,
                    guidance="Updated guidance",
                    evidence=EvidenceInput(
                        source_id=submission.evidence.source_id,
                        text="Overwritten evidence",
                    ),
                ),
                actor=None,
            )
        assert await store.inspect(original.id) == original

        edit = ReviseInput(
            expected_revision=1,
            guidance="Updated guidance",
            evidence=EvidenceInput(
                source_id="fixture:second-source", text="New evidence"
            ),
        )
        revised = await store.revise(original.id, edit, actor=None)
        # This would create a new Learning before discovering the source conflict.
        with pytest.raises(LearningConflict):
            await store.remember(
                RememberInput(
                    guidance="Another learning",
                    evidence=EvidenceInput(
                        source_id=edit.evidence.source_id, text="Changed evidence"
                    ),
                ),
                actor=None,
            )
        assert await store.inspect(original.id) == revised
        async with store.database.session() as session:
            result = await session.run(
                "MATCH (n) RETURN [label IN labels(n) WHERE label <> 'SearchableRevision'][0] AS label, count(*) AS count"
            )
            assert {row["label"]: row["count"] for row in await result.data()} == {
                "Learning": 1,
                "LearningRevision": 2,
                "Evidence": 2,
            }

    run(scenario())


def test_unknown_learnings_are_not_created_by_inspect_revise_or_retire(
    store: LearningStore, run, submission: RememberInput
) -> None:
    async def scenario() -> None:
        missing = uuid4()
        with pytest.raises(LearningNotFound):
            await store.inspect(missing)
        with pytest.raises(LearningNotFound):
            await store.revise(
                missing,
                ReviseInput(expected_revision=1, **submission.model_dump()),
                actor=None,
            )
        with pytest.raises(LearningNotFound):
            await store.retire(
                missing,
                RetireInput(expected_revision=1, reason="No longer applies"),
                actor=None,
            )
        assert await store.list_active() == []

    run(scenario())
