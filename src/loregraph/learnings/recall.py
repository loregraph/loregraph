"""Read scoped guidance and explain inclusion and explicit overrides per file."""

from pathlib import PurePosixPath

from neo4j import AsyncManagedTransaction

from loregraph.learnings.annotations import matched_annotations
from loregraph.learnings.audience import AudienceFilter
from loregraph.learnings.models import (
    LearningRef,
    LearningRelation,
    ModuleInput,
    RecalledLearning,
    RecallInput,
    RecallResult,
    ScopeKind,
    ScopeMatch,
    SuppressedMatch,
)
from loregraph.learnings.scopes import active_learning, active_rows, read_modules


def _memberships(
    paths: tuple[str, ...], modules: list[ModuleInput]
) -> dict[str, dict[str, list[str]]]:
    """Map each path to the module patterns it matches."""
    return {
        path: {
            module.name: [
                pattern
                for pattern in module.patterns
                if PurePosixPath(path).full_match(pattern, case_sensitive=True)
            ]
            for module in modules
        }
        for path in paths
    }


async def recall(
    tx: AsyncManagedTransaction, request: RecallInput, audience: AudienceFilter
) -> RecallResult:
    modules = await read_modules(tx)
    memberships = _memberships(request.files, modules)
    matched_modules = tuple(
        sorted(
            {
                name
                for groups in memberships.values()
                for name, patterns in groups.items()
                if patterns
            }
        )
    )
    rows = await active_rows(tx, request.files, matched_modules, audience=audience)
    candidates = {
        LearningRef(
            learning_id=row["id"], revision=row["revision"]["number"]
        ): active_learning(row)
        for row in rows
    }
    superseded = {
        LearningRef(learning_id=row["id"], revision=row["revision"]["number"]): tuple(
            LearningRef.model_validate(ref) for ref in row["superseded_by"]
        )
        for row in rows
        if row["superseded_by"]
    }
    included: dict[LearningRef, RecalledLearning] = {}
    suppressed: list[SuppressedMatch] = []
    for path in request.files:
        matches: dict[LearningRef, list[ScopeMatch]] = {}
        for ref, candidate in candidates.items():
            reasons = []
            if candidate.scope.repository_wide:
                reasons.append(ScopeMatch(file=path, kind=ScopeKind.REPOSITORY))
            if path in candidate.scope.files:
                reasons.append(ScopeMatch(file=path, kind=ScopeKind.FILE))
            for module in candidate.scope.modules:
                for pattern in memberships[path].get(module, []):
                    reasons.append(
                        ScopeMatch(
                            file=path,
                            kind=ScopeKind.MODULE,
                            module=module,
                            pattern=pattern,
                        )
                    )
            if reasons:
                matches[ref] = reasons

        exceptions: dict[LearningRef, list[LearningRef]] = {}
        for ref in matches:
            if ref not in superseded:
                for target in candidates[ref].exception_to:
                    if target in matches:
                        exceptions.setdefault(target, []).append(ref)
        # Every applicable exception remains relevant to the override chain, even
        # when a more specific exception suppresses that exception in turn.
        for ref, reasons in matches.items():
            if ref in superseded or ref in exceptions:
                relation = (
                    LearningRelation.SUPERSEDES
                    if ref in superseded
                    else LearningRelation.EXCEPTION_TO
                )
                by = superseded[ref] if ref in superseded else tuple(exceptions[ref])
                suppressed.append(
                    SuppressedMatch(learning=ref, file=path, relation=relation, by=by)
                )
            else:
                if ref not in included:
                    included[ref] = RecalledLearning(
                        **candidates[ref].model_dump(), matches=[]
                    )
                included[ref].matches.extend(reasons)
    return RecallResult(
        files=request.files,
        learnings=list(included.values()),
        suppressed=suppressed,
        annotations=matched_annotations(list(included.values()), modules),
    )
