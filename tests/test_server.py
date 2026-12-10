"""The MCP adapter keeps context bounded and exposes domain errors safely."""

import json
from uuid import uuid4

from fastmcp import Client

from loregraph.db import Database
from loregraph.learnings.models import Learning, RememberInput, TopicInput
from loregraph.learnings.store import LearningStore
from loregraph.learnings.topics import TopicStore
from loregraph.server import create_server


def test_mcp_context_and_domain_error(
    store: LearningStore, run, submission: RememberInput
) -> None:
    async def scenario() -> None:
        actor_id = uuid4()
        settings = store.database.settings.model_copy(
            update={"local_actor_id": actor_id, "local_actor_name": "Local reviewer"}
        )
        graph = LearningStore(Database(settings), embedder=store.embedder)
        async with Client(create_server(graph)) as client:
            saved = await client.call_tool(
                "remember", {"request": submission.model_dump(mode="json")}
            )
            learning = Learning.model_validate(saved.data, from_attributes=True)
            assert learning.created_by == actor_id
            assert learning.revisions[0].evidence.submitted_by == actor_id
            response = await client.call_tool(
                "recall", {"request": {"files": ["app/example.rb"], "max_chars": 2000}}
            )
            context = response.content[0].text
            assert len(context) <= 2000
            assert (
                json.loads(context)["learnings"][0]["guidance"] == submission.guidance
            )

            missing = await client.call_tool(
                "inspect", {"learning_id": str(uuid4())}, raise_on_error=False
            )
            assert missing.is_error
            assert "not found" in missing.content[0].text.lower()

    run(scenario())


def test_mcp_topic_schema_reflects_the_repository_catalog(
    store: LearningStore, run, submission: RememberInput
) -> None:
    async def scenario() -> None:
        graph = LearningStore(
            Database(store.database.settings), embedder=store.embedder
        )
        catalog = TopicStore(store.database)
        async with Client(create_server(graph)) as client:
            tools = {tool.name: tool.input_schema for tool in await client.list_tools()}
            recall = tools["recall"]["properties"]["request"]["properties"]
            assert recall["topic_names"]["maxItems"] == 0

            await catalog.add(TopicInput(name="Database", description="Data access."))
            tools = {tool.name: tool.input_schema for tool in await client.list_tools()}
            for tool in ("remember", "recall"):
                fields = tools[tool]["properties"]["request"]["properties"]
                assert fields["topic_names"]["items"]["enum"] == ["Database"]
            revise = tools["revise"]["properties"]["request"]["properties"]
            assignment = revise["topic_assignment"]["anyOf"][0]["properties"]
            assert assignment["topic_names"]["items"]["enum"] == ["Database"]
            assert assignment["expected_topic_names"]["items"]["enum"] == ["Database"]

            response = await client.call_tool("topics", {})
            assert response.data[0].name == "Database"
            remembered = await client.call_tool(
                "remember",
                {
                    "request": {
                        **submission.model_dump(mode="json"),
                        "topic_names": ["Database"],
                    }
                },
            )
            learning = Learning.model_validate(remembered.data, from_attributes=True)
            response = await client.call_tool(
                "recall", {"request": {"topic_names": ["Database"]}}
            )
            context = json.loads(response.content[0].text)
            assert [item["id"] for item in context["learnings"]] == [str(learning.id)]
            assert context["learnings"][0]["topics"][0]["name"] == "Database"
            assert not context["scope_checked"]

    run(scenario())
