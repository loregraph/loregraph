import json
from uuid import uuid4

import pytest
from fastmcp import Client
from test_consolidation import ControlledConsolidator
from test_explorer import ORIGIN, local_client
from test_proposals import ControlledExtractor

from loregraph.actors import Actor, ActorKind
from loregraph.consolidation.models import ConsolidationEdit
from loregraph.consolidation.store import ConsolidationStore
from loregraph.db import Database
from loregraph.errors import LearningConflict, LearningForbidden
from loregraph.learnings.audience import AudienceFilter
from loregraph.learnings.models import (
    Audience,
    EvidenceInput,
    LearningRef,
    LearningScope,
    ModuleInput,
    RecallInput,
    RememberInput,
    RetireInput,
    RetrievalChannel,
    ReviseInput,
    ScopeAnnotation,
    TopicInput,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.search import search_hits
from loregraph.learnings.store import LearningStore
from loregraph.learnings.topics import TopicStore
from loregraph.proposals.models import ExtractionResult, ProposalContent, ProposalEdit
from loregraph.proposals.store import ProposalStore
from loregraph.proposals.synthesis import synthesis_context
from loregraph.reviews import ReviewRequest
from loregraph.server import create_server

ANA = Actor(id=uuid4(), kind=ActorKind.VERIFIED_PERSON, name="Ana")
SAM = Actor(id=uuid4(), kind=ActorKind.VERIFIED_PERSON, name="Sam")


def test_mcp_recall_uses_the_request_actor_and_supports_explicit_lookup(
    store: LearningStore, run
) -> None:
    async def scenario():
        shared = await store.remember(
            RememberInput(
                guidance="Test exports.",
                evidence=EvidenceInput(source_id="old", text="Test exports."),
            ),
            actor=SAM,
        )
        async with store.database.session() as session:
            await (await session.run("MATCH (l:Learning) REMOVE l.audience")).consume()
        assert await store.inspect(shared.id) == shared
        graph = LearningStore(Database(store.database.settings), store.embedder)
        actor = ANA
        async with Client(
            create_server(graph, actor_for_request=lambda: actor)
        ) as client:
            saved = await client.call_tool(
                "remember",
                {
                    "request": {
                        "audience": "personal",
                        "guidance": "Use inline examples for exports.",
                        "evidence": {
                            "source_id": "ana",
                            "text": "I prefer inline examples.",
                        },
                    }
                },
            )
            preference = saved.data.id
            request = {"query": "exports"}
            recalled = await client.call_tool("recall", {"request": request})
            items = json.loads(recalled.content[0].text)["learnings"]
            assert {item["id"] for item in items} == {str(shared.id), str(preference)}

            actor = SAM
            recalled = await client.call_tool("recall", {"request": request})
            assert [
                item["id"] for item in json.loads(recalled.content[0].text)["learnings"]
            ] == [str(shared.id)]
            lookup = await client.call_tool(
                "recall",
                {
                    "request": {
                        **request,
                        "audience": "personal",
                        "creator": str(ANA.id),
                    }
                },
            )
            (item,) = json.loads(lookup.content[0].text)["learnings"]
            assert (item["id"], item["audience"], item["created_by"]) == (
                str(preference),
                "personal",
                str(ANA.id),
            )
            listed = await client.call_tool(
                "learning_list", {"audience": "personal", "creator": str(ANA.id)}
            )
            assert [item.id for item in listed.data] == [preference]
            denied = await client.call_tool(
                "retire",
                {
                    "learning_id": str(preference),
                    "request": {"expected_revision": 1, "reason": "Unused."},
                },
                raise_on_error=False,
            )
            assert denied.is_error and "Only the creator" in denied.content[0].text

    run(scenario())


def test_ineligible_preferences_do_not_use_up_search_slots(
    store: LearningStore, run
) -> None:
    async def scenario():
        for key in ("a", "b", "c"):
            await store.remember(
                RememberInput(
                    audience=Audience.PERSONAL,
                    guidance="Quartz.",
                    evidence=EvidenceInput(source_id=key, text="Quartz."),
                ),
                actor=SAM,
            )
        wanted = await store.remember(
            RememberInput(
                guidance="Choose the quartz adapter.",
                evidence=EvidenceInput(source_id="wanted", text="Choose quartz."),
            ),
            actor=ANA,
        )
        async with store.database.session() as session:
            await (
                await session.run(
                    "MATCH (:Learning {id: $id})-[:HAS_REVISION]->(r) SET r.embedding = $vector",
                    id=str(wanted.id),
                    vector=[0.8, 0.6] + [0.0] * 382,
                )
            ).consume()
            hits = await session.execute_read(
                search_hits,
                "quartz",
                store.embedder.query("quartz"),
                1,
                AudienceFilter(personal_creator=ANA.id),
            )
        for channel in (RetrievalChannel.KEYWORD, RetrievalChannel.VECTOR):
            assert [key for key, _ in hits[channel]] == [wanted.id]

    run(scenario())


def test_preferences_need_matching_scope_and_task_even_with_a_shared_hit(
    store: LearningStore, run, monkeypatch
) -> None:
    async def scenario():
        await ModuleStore(store.database).set(
            ModuleInput(name="reports", patterns=("reports/**",))
        )
        await TopicStore(store.database).add(TopicInput(name="Reports"))
        scope = LearningScope(modules=("reports",))
        shared = await store.remember(
            RememberInput(
                guidance="Keep export headers.",
                evidence=EvidenceInput(source_id="export", text="Keep export headers."),
            ),
            actor=None,
        )
        personal = await store.remember(
            RememberInput(
                audience=Audience.PERSONAL,
                scope=scope,
                topic_names=("Reports",),
                guidance="Use blue icons.",
                evidence=EvidenceInput(source_id="icons", text="I like blue icons."),
                annotations=(
                    ScopeAnnotation(
                        scope=scope,
                        risk_level="high",
                        reason="Check contrast.",
                        applicability="Changing icons.",
                    ),
                ),
            ),
            actor=ANA,
        )
        monkeypatch.setattr(
            store.embedder, "query", lambda text: [0.0, 1.0] + [0.0] * 382
        )
        files = ("reports/page.py",)
        request = RecallInput(
            files=files, query="export headers", topic_names=("Reports",)
        )
        result = await store.recall(request, actor_id=ANA.id)
        assert [item.id for item in result.learnings] == [shared.id]
        assert result.annotations == []
        unscoped = await store.recall(
            request.model_copy(update={"files": ()}), actor_id=ANA.id
        )
        assert [item.id for item in unscoped.learnings] == [shared.id]
        preferences = RecallInput(
            files=files, query="blue icons", audience=Audience.PERSONAL
        )
        matched = await store.recall(preferences, actor_id=ANA.id)
        assert [item.id for item in matched.learnings] == [personal.id]
        assert matched.annotations[0].created_by == ANA.id
        assert not (
            await store.recall(
                preferences.model_copy(update={"files": ("api.py",)}), actor_id=ANA.id
            )
        ).learnings
        assert not await store.annotations(files, actor_id=SAM.id)
        assert (
            await store.annotations(
                files, actor_id=SAM.id, audience=Audience.PERSONAL, creator=ANA.id
            )
            == matched.annotations
        )
        assert not (
            await store.recall(RecallInput(topic_names=("Reports",)), actor_id=SAM.id)
        ).learnings
        assert [item.id for item in await store.list_active()] == [shared.id]
        assert not (
            await store.recall(RecallInput(files=files, audience=Audience.PERSONAL))
        ).learnings

    run(scenario())


def test_only_owner_can_change_preferences_and_overrides_stay_in_one_audience(
    store: LearningStore, run
) -> None:
    async def scenario():
        request = RememberInput(
            audience=Audience.PERSONAL,
            guidance="Use short examples.",
            evidence=EvidenceInput(source_id="short", text="I like short examples."),
        )
        with pytest.raises(LearningForbidden):
            await store.remember(request, actor=None)
        saved = await store.remember(request, actor=ANA)
        with pytest.raises(LearningForbidden):
            await store.remember(request, actor=SAM)
        with pytest.raises(LearningConflict):
            await store.remember(
                request.model_copy(update={"audience": Audience.SHARED}), actor=ANA
            )
        target = LearningRef(learning_id=saved.id, revision=1)
        with pytest.raises(LearningConflict, match="Overrides"):
            await store.remember(
                RememberInput(
                    guidance="Use long examples.",
                    supersedes=(target,),
                    evidence=EvidenceInput(source_id="long", text="Use long examples."),
                ),
                actor=ANA,
            )
        with pytest.raises(LearningConflict, match="Overrides"):
            await store.remember(
                RememberInput(
                    audience=Audience.PERSONAL,
                    guidance="Use long examples.",
                    exception_to=(target,),
                    evidence=EvidenceInput(
                        source_id="other", text="I prefer long examples."
                    ),
                ),
                actor=SAM,
            )
        change = ReviseInput(
            expected_revision=1,
            guidance="Use one short example.",
            evidence=EvidenceInput(source_id="one", text="Use one."),
        )
        with pytest.raises(LearningForbidden):
            await store.revise(saved.id, change, actor=SAM)
        revised = await store.revise(saved.id, change, actor=ANA)
        assert revised.audience == Audience.PERSONAL and revised.created_by == ANA.id
        retirement = RetireInput(expected_revision=2, reason="No longer useful.")
        with pytest.raises(LearningForbidden):
            await store.retire(saved.id, retirement, actor=SAM)
        retired = await store.retire(saved.id, retirement, actor=ANA)
        assert retired.retired_by == ANA.id and len(retired.revisions) == 2
        assert not await store.list_active(actor_id=ANA.id)

    run(scenario())


def test_explorer_filters_preferences_and_checks_topic_edits(
    store: LearningStore, run, monkeypatch
) -> None:
    async def scenario():
        monkeypatch.setattr(store.database.settings, "local_actor_id", SAM.id)
        monkeypatch.setattr(store.database.settings, "local_actor_name", SAM.name)
        await TopicStore(store.database).add(TopicInput(name="Testing"))
        for actor in (ANA, store.database.settings.local_actor):
            assert actor is not None
            await store.remember(
                RememberInput(
                    audience=Audience.PERSONAL,
                    guidance="Use fixtures.",
                    evidence=EvidenceInput(
                        source_id=actor.name, text="I like fixtures."
                    ),
                ),
                actor=actor,
            )
        async with local_client(store) as client:
            url = "/api/explorer/learnings"
            other = await client.get(
                url,
                params={
                    "audience": "personal",
                    "creator": str(ANA.id),
                    "q": "fixtures",
                },
            )
            (item,) = other.json()["items"]
            assert item["audience"] == "personal" and item["created_by"] == str(ANA.id)
            (mine,) = (await client.get(url, params={"audience": "mine"})).json()[
                "items"
            ]
            assert mine["created_by"] == str(SAM.id)
            assert (await client.get(url, params={"audience": "shared"})).json()[
                "items"
            ] == []
            assignment = {"expected_topic_names": [], "topic_names": ["Testing"]}
            for learning, expected in [(item, 403), (mine, 200)]:
                result = await client.put(
                    f"{url}/{learning['id']}/topics",
                    headers={"Origin": ORIGIN},
                    json=assignment,
                )
                assert result.status_code == expected, result.text

    run(scenario())


def test_personal_proposal_belongs_to_submitter_through_review_and_revision(
    store: LearningStore, run
) -> None:
    async def scenario():
        content = ProposalContent(
            audience=Audience.PERSONAL,
            guidance="Use small examples.",
            quote="I like small examples.",
        )
        extractor = ControlledExtractor(ExtractionResult(proposals=[content]))
        proposals = ProposalStore(store.database, extractor, store.embedder)
        job = await proposals.enqueue(
            EvidenceInput(source_id="ana", text=content.quote), actor=ANA
        )
        await proposals.process(job.id)
        (proposal,) = await proposals.list()
        assert not await proposals.list(
            audience=AudienceFilter(personal_creator=SAM.id)
        )
        review = ReviewRequest(expected_version=1, reason="Checked evidence.")
        with pytest.raises(LearningForbidden):
            await proposals.edit(
                proposal.id,
                ProposalEdit(
                    expected_version=1,
                    content=content.model_copy(update={"audience": Audience.SHARED}),
                ),
                actor=SAM,
            )
        with pytest.raises(LearningForbidden):
            await proposals.dismiss(proposal.id, review, actor=SAM)
        with pytest.raises(LearningForbidden):
            await proposals.accept(proposal.id, review, actor=SAM)
        accepted = await proposals.accept(proposal.id, review, actor=ANA)
        assert accepted.learning_id is not None
        learning = await store.inspect(accepted.learning_id)
        assert learning.created_by == ANA.id and learning.audience == Audience.PERSONAL

        followup = await proposals.enqueue(
            EvidenceInput(source_id="followup", text=content.quote), actor=ANA
        )
        other_context = await synthesis_context(
            store.database, store.embedder, followup.evidence, submitted_by=SAM.id
        )
        assert not other_context.learnings and not other_context.evidence
        extractor.result = ExtractionResult(
            proposals=[
                ProposalContent(
                    action="reinforce",
                    target=LearningRef(learning_id=learning.id, revision=1),
                    audience=Audience.PERSONAL,
                    guidance=content.guidance,
                    quote=content.quote,
                )
            ]
        )
        await proposals.process(followup.id)
        (reinforcement,) = await proposals.list()
        await proposals.accept(reinforcement.id, review, actor=ANA)
        assert (await store.inspect(learning.id)).current_revision == 2

    run(scenario())


@pytest.mark.parametrize("action", ["merge", "conflict", "retire"])
def test_consolidation_only_compares_and_changes_one_owners_preferences(
    store: LearningStore, run, action
) -> None:
    async def scenario():
        for actor, key in (
            (ANA, "first"),
            (ANA, "second"),
            (SAM, "other"),
            (None, "shared"),
        ):
            await store.remember(
                RememberInput(
                    audience=Audience.PERSONAL if actor else Audience.SHARED,
                    guidance="Use small examples.",
                    scope=LearningScope(files=("tests.py",)),
                    evidence=EvidenceInput(source_id=key, text="Use small examples."),
                ),
                actor=actor,
            )
        comparisons = ConsolidationStore(
            store.database, ControlledConsolidator(action), store.embedder
        )
        sam = AudienceFilter(personal_creator=SAM.id)
        assert not await comparisons.scan(audience=sam)
        (identifier,) = await comparisons.scan()
        pair = await comparisons.process(identifier)
        assert not await comparisons.list(audience=sam)
        assert {source.created_by for source in pair.sources} == {ANA.id}
        assert pair.decision is not None
        review = ReviewRequest(expected_version=pair.version, reason="Verified.")
        with pytest.raises(LearningForbidden):
            await comparisons.edit(
                identifier,
                ConsolidationEdit(
                    expected_version=pair.version, decision=pair.decision
                ),
                actor=SAM,
            )
        for accept in (True, False):
            with pytest.raises(LearningForbidden):
                await comparisons.review(identifier, review, actor=SAM, accept=accept)
        await comparisons.review(identifier, review, actor=ANA, accept=True)
        request = RecallInput(files=("tests.py",), audience=Audience.PERSONAL)
        mine = await store.recall(request, actor_id=ANA.id)
        assert len(mine.learnings) == {"merge": 1, "retire": 0, "conflict": 2}[action]
        assert bool(mine.conflicts) == (action == "conflict")
        others = await store.recall(RecallInput(files=("tests.py",)), actor_id=SAM.id)
        assert {item.created_by for item in others.learnings} == {SAM.id, None}
        assert not others.suppressed and not others.conflicts

    run(scenario())
