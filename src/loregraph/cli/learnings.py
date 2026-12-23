"""Save, inspect, revise, and recall explicit guidance."""

from typing import Annotated
from uuid import UUID

import typer
from pydantic import TypeAdapter

from loregraph.cli.common import (
    EvidenceFiles,
    ExceptionTargets,
    JsonFile,
    RepositoryRoot,
    ScopeFiles,
    ScopeModules,
    SupersededTargets,
    learning_refs,
    repository_paths,
    run_command,
    run_operations,
)
from loregraph.learnings.models import (
    ActiveLearning,
    Audience,
    EvidenceInput,
    Learning,
    LearningScope,
    RecalledAnnotation,
    RecallInput,
    RememberInput,
    RetireInput,
    ReviseInput,
)
from loregraph.learnings.store import LearningStore

app = typer.Typer()
Topics = Annotated[
    list[str] | None,
    typer.Option("--topic", help="Existing topic name. Repeat as needed."),
]
AudienceOption = Annotated[
    Audience | None,
    typer.Option(help="Narrow shared guidance and your preferences to one audience."),
]
CreatorOption = Annotated[
    UUID | None,
    typer.Option(help="With --audience personal, look up this actor's preferences."),
]


@app.command()
def remember(
    guidance: Annotated[
        str, typer.Argument(help="The guidance an agent should follow.")
    ],
    source_id: Annotated[
        str, typer.Option(help="Stable ID for this correction or excerpt.")
    ],
    evidence: Annotated[
        str, typer.Option(help="Original text supporting this guidance.")
    ],
    rationale: Annotated[
        str | None, typer.Option(help="Why the guidance matters.")
    ] = None,
    file: ScopeFiles = None,
    module: ScopeModules = None,
    evidence_file: EvidenceFiles = None,
    exception_to: ExceptionTargets = None,
    supersedes: SupersededTargets = None,
    topic: Topics = None,
    audience: Annotated[
        Audience, typer.Option(help="Shared guidance or your personal preference.")
    ] = Audience.SHARED,
    repo_root: RepositoryRoot = None,
) -> None:
    """Save explicit guidance, or return an identical prior submission."""
    result = run_operations(
        lambda ops: ops.call(
            "remember",
            TypeAdapter(Learning),
            request=RememberInput(
                audience=audience,
                guidance=guidance,
                rationale=rationale,
                evidence=EvidenceInput(
                    source_id=source_id,
                    text=evidence,
                    files=repository_paths(evidence_file, repo_root),
                ),
                scope=LearningScope(
                    files=repository_paths(file, repo_root),
                    modules=tuple(module or ()),
                ),
                exception_to=learning_refs(exception_to),
                supersedes=learning_refs(supersedes),
                topic_names=tuple(topic or ()),
            ),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command()
def inspect(learning_id: UUID) -> None:
    """Show a learning, every revision, and the evidence behind each revision."""
    result = run_operations(
        lambda ops: ops.call("inspect", TypeAdapter(Learning), learning_id=learning_id)
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("remember-json")
def remember_json(path: JsonFile) -> None:
    """Save a complete RememberInput JSON file, including applicability and citations."""
    result = run_operations(
        lambda ops: ops.call(
            "remember",
            TypeAdapter(Learning),
            request=RememberInput.model_validate_json(path.read_text()),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("revise-json")
def revise_json(learning_id: UUID, path: JsonFile) -> None:
    """Apply a complete ReviseInput JSON file with expected_revision and citations."""
    result = run_operations(
        lambda ops: ops.call(
            "revise",
            TypeAdapter(Learning),
            learning_id=learning_id,
            request=ReviseInput.model_validate_json(path.read_text()),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command()
def revise(
    learning_id: UUID,
    guidance: str,
    expected_revision: Annotated[
        int, typer.Option(min=1, help="The revision you inspected.")
    ],
    source_id: Annotated[
        str, typer.Option(help="Stable ID for the supporting excerpt.")
    ],
    evidence: Annotated[
        str, typer.Option(help="Original text supporting this revision.")
    ],
    rationale: Annotated[
        str | None, typer.Option(help="Why the guidance matters.")
    ] = None,
    file: ScopeFiles = None,
    module: ScopeModules = None,
    evidence_file: EvidenceFiles = None,
    exception_to: ExceptionTargets = None,
    supersedes: SupersededTargets = None,
    repo_root: RepositoryRoot = None,
) -> None:
    """Append full replacement guidance, rationale, scope, and relationship targets."""
    result = run_operations(
        lambda ops: ops.call(
            "revise",
            TypeAdapter(Learning),
            learning_id=learning_id,
            request=ReviseInput(
                expected_revision=expected_revision,
                guidance=guidance,
                rationale=rationale,
                evidence=EvidenceInput(
                    source_id=source_id,
                    text=evidence,
                    files=repository_paths(evidence_file, repo_root),
                ),
                scope=LearningScope(
                    files=repository_paths(file, repo_root),
                    modules=tuple(module or ()),
                ),
                exception_to=learning_refs(exception_to),
                supersedes=learning_refs(supersedes),
            ),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command()
def retire(
    learning_id: UUID,
    expected_revision: Annotated[
        int, typer.Option(min=1, help="The revision you inspected.")
    ],
    reason: Annotated[
        str, typer.Option(help="Why this learning should no longer apply.")
    ],
) -> None:
    """Stop using a learning while keeping its history and evidence."""
    result = run_operations(
        lambda ops: ops.call(
            "retire",
            TypeAdapter(Learning),
            learning_id=learning_id,
            request=RetireInput(expected_revision=expected_revision, reason=reason),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("list")
def list_learnings(
    audience: AudienceOption = None, creator: CreatorOption = None
) -> None:
    """List current active guidance with scopes, excluding superseded revisions."""
    result = run_operations(
        lambda ops: ops.call(
            "learning_list",
            TypeAdapter(list[ActiveLearning]),
            audience=audience,
            creator=creator,
        )
    )
    typer.echo(TypeAdapter(list[ActiveLearning]).dump_json(result, indent=2).decode())


@app.command()
def recall(
    files: Annotated[
        list[str] | None,
        typer.Argument(help="Files to work on, relative to the repository root."),
    ] = None,
    repo_root: RepositoryRoot = None,
    query: Annotated[
        str | None,
        typer.Option("--query", help="Task text for keyword and semantic search."),
    ] = None,
    topic: Topics = None,
    audience: AudienceOption = None,
    creator: CreatorOption = None,
    limit: Annotated[int, typer.Option(min=1, max=100)] = 8,
    max_chars: Annotated[
        int,
        typer.Option(
            min=512, max=100000, help="Maximum characters in the returned JSON context."
        ),
    ] = 6000,
    explain: Annotated[
        bool, typer.Option(help="Include retrieval channel ranks and scores.")
    ] = False,
) -> None:
    """Find current guidance and explain matches and overrides for each requested file."""
    result = run_operations(
        lambda ops: ops.call(
            "recall",
            TypeAdapter(str),
            request=RecallInput(
                audience=audience,
                creator=creator,
                files=repository_paths(files, repo_root),
                query=query,
                topic_names=tuple(topic or ()),
                limit=limit,
                max_chars=max_chars,
                explain=explain,
            ),
        )
    )
    typer.echo(result)


@app.command("index")
def rebuild_index() -> None:
    """Embed and index current active guidance, including records from earlier phases."""
    count = run_command(lambda database: LearningStore(database).rebuild_index())
    typer.echo(f"Indexed {count} current revisions.")


@app.command("annotations")
def scope_annotations(
    files: Annotated[list[str], typer.Argument()],
    repo_root: RepositoryRoot = None,
    audience: AudienceOption = None,
    creator: CreatorOption = None,
) -> None:
    """Show all effective annotations for these files, including source revisions."""
    result = run_operations(
        lambda ops: ops.call(
            "annotations",
            TypeAdapter(list[RecalledAnnotation]),
            files=repository_paths(files, repo_root),
            audience=audience,
            creator=creator,
        )
    )
    typer.echo(
        TypeAdapter(list[RecalledAnnotation]).dump_json(result, indent=2).decode()
    )
