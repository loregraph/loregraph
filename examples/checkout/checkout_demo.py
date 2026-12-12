"""Run the README's fictional review in the isolated checkout demo."""

import argparse
import asyncio
import logging
import os

import uvicorn

from loregraph.config import Settings
from loregraph.consolidation.models import ConsolidationAction, ConsolidationDecision
from loregraph.consolidation.store import ConsolidationStore
from loregraph.db import Database, initialize_schema
from loregraph.learnings.models import (
    EvidenceInput,
    EvidenceReference,
    GuidanceContent,
    LearningScope,
    ModuleInput,
    RecallInput,
    RememberInput,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.store import LearningStore
from loregraph.proposals.models import SynthesisLearning
from loregraph.resources import EXPLORER_DIST
from loregraph.web import create_web_app

SCOPE = LearningScope(modules=("Checkout",))
RECEIPT = RememberInput(
    guidance="Send the order receipt after checkout commits.",
    applicability="Checkout emails a customer.",
    scope=SCOPE,
    evidence=EvidenceInput(
        source_id="demo/receipt-review",
        text="A rolled-back order should never get a receipt. Send the email after the commit.",
        files=("checkout/receipts.py",),
    ),
)
SHIPPING = RememberInput(
    guidance="Dispatch the shipping update after the order transaction commits.",
    applicability="Checkout notifies the carrier.",
    scope=SCOPE,
    evidence=EvidenceInput(
        source_id="demo/shipping-review",
        text="The carrier saw a shipment we rolled back. Wait for the order to commit before notifying them.",
        files=("checkout/shipping.py",),
    ),
)


class CheckoutMerge:
    """Supply the prepared decision in place of a model call."""

    async def compare(
        self, sources: list[SynthesisLearning], modules: list[ModuleInput]
    ) -> ConsolidationDecision:
        targets = {s.content.evidence.source_id: s.target for s in sources}
        return ConsolidationDecision(
            action=ConsolidationAction.MERGE,
            reason="Both reviews describe the same timing decision. One rule covers "
            "both recipients and keeps the two original examples.",
            target=targets[RECEIPT.evidence.source_id],
            content=GuidanceContent(
                guidance="Send receipts and shipping notifications after the order commits.",
                applicability="A message leaves checkout and depends on the order being saved.",
                rationale="A rollback cannot take back a message already delivered.",
                scope=SCOPE,
                supersedes=(targets[SHIPPING.evidence.source_id],),
            ),
            citations=tuple(
                EvidenceReference(
                    source_id=rule.evidence.source_id, quote=rule.evidence.text
                )
                for rule in (RECEIPT, SHIPPING)
            ),
        )


async def seed(settings: Settings) -> None:
    await initialize_schema(settings)
    async with Database(settings) as db:
        await ModuleStore(db).set(
            ModuleInput(name="Checkout", patterns=("checkout/**/*.py",))
        )
        graph = LearningStore(db)
        receipt = await graph.remember(RECEIPT, actor=None)
        shipping = await graph.remember(SHIPPING, actor=None)
        comparisons = ConsolidationStore(db, CheckoutMerge(), graph.embedder)
        await comparisons.scan()
        # A previous start may already have queued, processed or reviewed this pair.
        for item in await comparisons.list():
            if {(ref.learning_id, ref.revision) for ref in item.inputs} == {
                (receipt.id, 1),
                (shipping.id, 1),
            }:
                await comparisons.process(item.id)
                return
        raise RuntimeError("The two checkout reviews did not produce a comparison.")


async def recall(settings: Settings) -> None:
    path = "checkout/confirmations.py"
    query = "When should checkout notify a customer or carrier?"
    async with Database(settings) as db:
        graph = LearningStore(db)
        result = await graph.recall(RecallInput(files=(path,), query=query))
        print(f"{path} — {query}")
        print(f"Matching rules: {len(result.learnings)}")
        for hit in result.learnings:
            learning = await graph.inspect(hit.id)
            revision = learning.revisions[hit.revision - 1]
            print(f"\n{revision.guidance}")
            for citation in revision.citations:
                print(f"  {citation.evidence.source_id} — {citation.quote}")


if __name__ == "__main__":
    # Keep the demo transcript readable when Neo4j reports query deprecations.
    logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("serve", "recall"))
    action = parser.parse_args().action
    settings = Settings.load()
    if settings.neo4j_uri != "bolt://checkout-db:7687":
        parser.exit(1, "Run make demo from the LoreGraph checkout.\n")
    if action == "recall":
        asyncio.run(recall(settings))
    else:
        asyncio.run(seed(settings))
        port = int(os.environ["DEMO_PORT"])
        app = create_web_app(
            LearningStore(Database(settings)),
            port=port,
            explorer_dist=EXPLORER_DIST,
        )
        uvicorn.run(
            app, host="0.0.0.0", port=port, access_log=False, proxy_headers=False
        )
