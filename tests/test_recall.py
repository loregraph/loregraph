import asyncio
import multiprocessing
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from loregraph.config import Settings
from loregraph.db import Database
from loregraph.embeddings import Embedder
from loregraph.errors import LearningConflict, LearningNotFound
from loregraph.learnings.models import (
    EvidenceInput,
    LearningRef,
    LearningRelation,
    LearningScope,
    ModuleInput,
    RecallInput,
    RememberInput,
    RetireInput,
    ReviseInput,
    ScopeKind,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.store import LearningStore
from loregraph.learnings.transactions import remember_learning
from loregraph.paths import normalize_path, relative_path


def guidance(
    source: str,
    *,
    scope: LearningScope | None = None,
    files: tuple[str, ...] = (),
    exception_to: tuple[LearningRef, ...] = (),
    supersedes: tuple[LearningRef, ...] = (),
) -> RememberInput:
    return RememberInput(
        guidance=f"Guidance from {source}",
        evidence=EvidenceInput(
            source_id=source, text=f"Original correction: {source}", files=files
        ),
        scope=scope or LearningScope(),
        exception_to=exception_to,
        supersedes=supersedes,
    )


async def node_count(store: LearningStore) -> int:
    async with store.database.session() as session:
        result = await session.run("MATCH (n) RETURN count(n) AS count")
        return (await result.single(strict=True))["count"]


def test_recall_combines_scopes_without_duplicates_and_uses_current_module_patterns(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        modules = ModuleStore(store.database)
        await modules.set(
            ModuleInput(name="storage", patterns=("src/storage/**/*.py",))
        )
        await modules.set(ModuleInput(name="python", patterns=("src/**/*.py",)))
        module_rule = await store.remember(
            guidance(
                "module",
                scope=LearningScope(modules=("storage",)),
                files=("src/storage/a.py",),
            ),
            actor=None,
        )
        overlapping = await store.remember(
            guidance(
                "overlap",
                scope=LearningScope(modules=("storage", "python")),
            ),
            actor=None,
        )
        file_rule = await store.remember(
            guidance("file", scope=LearningScope(files=("src/storage/a.py",))),
            actor=None,
        )
        global_rule = await store.remember(guidance("global"), actor=None)
        count = await node_count(store)
        recalled = await store.recall(RecallInput(files=("src/storage/nested/b.py",)))
        by_id = {item.id: item for item in recalled.learnings}
        assert set(by_id) == {module_rule.id, overlapping.id, global_rule.id}
        assert len(recalled.learnings) == 3
        assert {match.module for match in by_id[overlapping.id].matches} == {
            "storage",
            "python",
        }
        assert by_id[module_rule.id].matches[0].pattern == "src/storage/**/*.py"
        assert by_id[module_rule.id].evidence_id == module_rule.revisions[0].evidence.id
        assert await node_count(store) == count  # Recall does not index unseen files.
        assert (await store.inspect(module_rule.id)).revisions[0].evidence.files == (
            "src/storage/a.py",
        )
        at_a = await store.recall(RecallInput(files=("./src/storage/a.py",)))
        assert (
            next(item for item in at_a.learnings if item.id == file_rule.id)
            .matches[0]
            .kind
            == ScopeKind.FILE
        )
        unrelated = await store.recall(RecallInput(files=("docs/design.md",)))
        assert [item.id for item in unrelated.learnings] == [global_rule.id]

        await modules.set(ModuleInput(name="storage", patterns=("services/**/*.py",)))
        changed = await store.recall(RecallInput(files=("src/storage/nested/b.py",)))
        assert {item.id for item in changed.learnings} == {
            overlapping.id,
            global_rule.id,
        }
        moved = await store.recall(RecallInput(files=("services/new.py",)))
        assert {item.id for item in moved.learnings} == {
            module_rule.id,
            overlapping.id,
            global_rule.id,
        }

    run(scenario())


def test_scope_edits_preserve_history_and_evidence_references_are_immutable(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        original_request = guidance(
            "original",
            scope=LearningScope(files=("./src/a.py", "src//a.py")),
            files=("./src/a.py",),
        )
        original = await store.remember(original_request, actor=None)
        assert original.revisions[0].scope.files == ("src/a.py",)
        with pytest.raises(LearningConflict):
            await store.remember(
                guidance(
                    "original",
                    scope=LearningScope(files=("src/b.py",)),
                    files=("src/a.py",),
                ),
                actor=None,
            )
        with pytest.raises(LearningConflict):
            await store.revise(
                original.id,
                ReviseInput(
                    expected_revision=1,
                    **guidance("original", files=("src/b.py",)).model_dump(),
                ),
                actor=None,
            )
        revision = ReviseInput(
            expected_revision=1,
            **guidance(
                "revision",
                scope=LearningScope(files=("src/b.py",)),
                files=("src/b.py",),
            ).model_dump(),
        )
        edited = await store.revise(original.id, revision, actor=None)
        assert edited.revisions[0] == original.revisions[0]
        assert edited.revisions[1].scope.files == ("src/b.py",)
        assert await store.revise(original.id, revision, actor=None) == edited
        assert await store.remember(original_request, actor=None) == edited
        assert (await store.recall(RecallInput(files=("src/a.py",)))).learnings == []
        result = await store.recall(RecallInput(files=("src/b.py",)))
        assert [(item.id, item.revision) for item in result.learnings] == [
            (original.id, 2)
        ]

    run(scenario())


def test_exceptions_are_per_file_follow_chains_and_pin_the_target_version(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        base = await store.remember(guidance("base"), actor=None)
        base_ref = LearningRef(learning_id=base.id, revision=1)
        exception = await store.remember(
            guidance(
                "exception",
                scope=LearningScope(files=("src/b.py",)),
                exception_to=(base_ref,),
            ),
            actor=None,
        )
        exception_ref = LearningRef(learning_id=exception.id, revision=1)
        nested = await store.remember(
            guidance(
                "nested",
                scope=LearningScope(files=("src/b.py",)),
                exception_to=(exception_ref,),
            ),
            actor=None,
        )
        result = await store.recall(RecallInput(files=("src/a.py", "src/b.py")))
        assert {item.id for item in result.learnings} == {base.id, nested.id}
        assert (
            next(item for item in result.learnings if item.id == base.id)
            .matches[0]
            .file
            == "src/a.py"
        )
        assert {item.learning for item in result.suppressed} == {
            base_ref,
            exception_ref,
        }
        assert all(
            item.file == "src/b.py" and item.relation == LearningRelation.EXCEPTION_TO
            for item in result.suppressed
        )
        assert next(
            item for item in result.suppressed if item.learning == base_ref
        ).by == (exception_ref,)

        await store.retire(
            nested.id,
            RetireInput(expected_revision=1, reason="Remove the nested exception"),
            actor=None,
        )
        result = await store.recall(RecallInput(files=("src/b.py",)))
        assert [item.id for item in result.learnings] == [exception.id]
        await store.retire(
            exception.id,
            RetireInput(expected_revision=1, reason="Restore the base rule"),
            actor=None,
        )
        result = await store.recall(RecallInput(files=("src/b.py",)))
        assert [(item.id, item.revision) for item in result.learnings] == [(base.id, 1)]
        exception = await store.remember(
            guidance(
                "new-exception",
                scope=LearningScope(files=("src/b.py",)),
                exception_to=(base_ref,),
            ),
            actor=None,
        )
        await store.revise(
            base.id,
            ReviseInput(expected_revision=1, **guidance("base-v2").model_dump()),
            actor=None,
        )
        result = await store.recall(RecallInput(files=("src/b.py",)))
        assert {item.id for item in result.learnings} == {base.id, exception.id}
        assert result.suppressed == []  # The old link cannot override a new revision.
        await store.retire(
            exception.id,
            RetireInput(expected_revision=1, reason="Remove the exception"),
            actor=None,
        )
        assert [
            item.id
            for item in (await store.recall(RecallInput(files=("src/b.py",)))).learnings
        ] == [base.id]

    run(scenario())


def _competing_replacement(
    settings: Settings, embedder: Embedder, base: LearningRef
) -> None:
    async def compete() -> None:
        async with Database(settings) as database:
            await LearningStore(database, embedder).remember(
                guidance("competitor", supersedes=(base,)), actor=None
            )

    with pytest.raises(LearningConflict):
        asyncio.run(compete())


def test_competing_writers_can_only_supersede_a_revision_once(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        original = await store.remember(guidance("base"), actor=None)
        base = LearningRef(learning_id=original.id, revision=1)
        child = multiprocessing.get_context("spawn").Process(
            target=_competing_replacement,
            args=(store.database.settings, store.embedder, base),
        )

        async def replace(tx):
            request = guidance("winner", supersedes=(base,))
            saved = await remember_learning(
                tx,
                request,
                datetime.now(UTC),
                store.embedder.documents([request.guidance])[0],
                actor=None,
                created_by=None,
            )
            child.start()
            # Commit only after the independent writer has reached a database lock.
            async with asyncio.timeout(20), store.database.session() as monitor:
                while child.is_alive():
                    row = await (
                        await monitor.run(
                            "SHOW TRANSACTIONS YIELD status WHERE status STARTS WITH 'Blocked' RETURN status"
                        )
                    ).single()
                    if row:
                        break
                    await asyncio.sleep(0.05)
            return saved

        try:
            async with store.database.session() as session:
                winner = await session.execute_write(replace)
            child.join(timeout=20)
            assert child.exitcode == 0
            assert (await store.inspect(original.id)).superseded_by == (
                LearningRef(learning_id=winner.id, revision=1),
            )
        finally:
            if child.is_alive():
                child.terminate()
                child.join()

    run(scenario())


def test_supersession_is_durable_and_applies_only_to_the_named_revision(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        base = await store.remember(guidance("old"), actor=None)
        replacement = await store.remember(
            guidance(
                "replacement",
                scope=LearningScope(files=("src/b.py",)),
                supersedes=(LearningRef(learning_id=base.id, revision=1),),
            ),
            actor=None,
        )
        result = await store.recall(RecallInput(files=("src/a.py", "src/b.py")))
        assert [item.id for item in result.learnings] == [replacement.id]
        assert {item.file for item in result.suppressed} == {"src/a.py", "src/b.py"}
        assert all(
            item.relation == LearningRelation.SUPERSEDES for item in result.suppressed
        )
        assert [item.id for item in await store.list_active()] == [replacement.id]
        assert (await store.inspect(base.id)).revisions == base.revisions
        replacement_ref = LearningRef(learning_id=replacement.id, revision=1)
        assert (await store.inspect(base.id)).superseded_by == (replacement_ref,)
        # Consolidated guidance can evolve while preserving its replacement link.
        with pytest.raises(LearningConflict):
            await store.remember(
                guidance(
                    "another-replacement",
                    supersedes=(LearningRef(learning_id=base.id, revision=1),),
                ),
                actor=None,
            )
        revised_replacement = await store.revise(
            replacement.id,
            ReviseInput(
                expected_revision=1,
                **guidance(
                    "replacement-v2",
                    scope=replacement.revisions[0].scope,
                    supersedes=replacement.revisions[0].supersedes,
                ).model_dump(),
            ),
            actor=None,
        )
        assert revised_replacement.current_revision == 2
        assert revised_replacement.revisions[0] == replacement.revisions[0]
        assert [item.id for item in await store.list_active()] == [replacement.id]
        await store.retire(
            replacement.id,
            RetireInput(expected_revision=2, reason="Replacement retired"),
            actor=None,
        )
        assert (
            await store.recall(RecallInput(files=("src/a.py", "src/b.py")))
        ).learnings == []
        assert await store.list_active() == []
        assert set((await store.inspect(base.id)).superseded_by) == {
            replacement_ref,
            LearningRef(learning_id=replacement.id, revision=2),
        }
        await store.revise(
            base.id,
            ReviseInput(expected_revision=1, **guidance("reconsidered").model_dump()),
            actor=None,
        )
        result = await store.recall(RecallInput(files=("src/a.py",)))
        assert [(item.id, item.revision) for item in result.learnings] == [(base.id, 2)]
        assert (await store.inspect(base.id)).superseded_by == ()
        with pytest.raises(LearningConflict):
            await store.remember(
                guidance(
                    "stale-target",
                    exception_to=(LearningRef(learning_id=base.id, revision=1),),
                ),
                actor=None,
            )

    run(scenario())


def test_invalid_scope_and_relationship_targets_roll_back_new_records(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        count = await node_count(store)
        with pytest.raises(LearningNotFound):
            await store.remember(
                guidance(
                    "missing-module",
                    scope=LearningScope(modules=("unknown",)),
                    files=("src/a.py",),
                ),
                actor=None,
            )
        with pytest.raises(LearningConflict):
            await store.remember(
                guidance(
                    "missing-target",
                    files=("src/b.py",),
                    exception_to=(LearningRef(learning_id=uuid4(), revision=1),),
                ),
                actor=None,
            )
        assert await node_count(store) == count

    run(scenario())


def test_worktrees_share_file_identity_and_paths_cannot_escape_the_root(
    store: LearningStore,
    run,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = tmp_path / "main", tmp_path / "worktree"
    first.mkdir()

    def git(*args: str) -> None:
        subprocess.run(
            [
                "git",
                "-C",
                str(first),
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "commit.gpgSign=false",
                "-c",
                "user.name=LoreGraph test",
                "-c",
                "user.email=test@example.invalid",
                *args,
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    git("init", "--quiet")
    git("commit", "--quiet", "--allow-empty", "-m", "Test worktrees")
    git("worktree", "add", "--detach", str(second))
    monkeypatch.chdir(first)
    first_path = relative_path(str(first / "src" / "new.py"))
    monkeypatch.chdir(second)
    second_path = relative_path(str(second / "src" / "new.py"))
    assert first_path == second_path == "src/new.py"
    for value in (
        "../outside.py",
        "src/../outside.py",
        "/outside.py",
        "C:\\outside.py",
        ".",
    ):
        with pytest.raises(ValueError):
            normalize_path(value)
    with pytest.raises(ValueError):
        relative_path(str(tmp_path / "outside.py"), second)

    async def scenario() -> None:
        saved = await store.remember(
            guidance(
                "worktree",
                scope=LearningScope(files=(first_path,)),
                files=(first_path,),
            ),
            actor=None,
        )
        result = await store.recall(RecallInput(files=(second_path,)))
        assert [item.id for item in result.learnings] == [saved.id]
        assert (
            await store.remember(
                guidance(
                    "worktree",
                    scope=LearningScope(files=(second_path,)),
                    files=(second_path,),
                ),
                actor=None,
            )
            == saved
        )

    run(scenario())
