"""Recovery planning contract. Detection is supplied separately by the experiment."""

from dataclasses import dataclass
from typing import Protocol

from mas_recovery.core.schemas import STAGES, Artifact, Stage


@dataclass(frozen=True)
class RecoveryPlan:
    rerun_stages: tuple[Stage, ...]
    retained_artifact_ids: tuple[str, ...]
    reset_environment: bool


class RecoveryPolicy(Protocol):
    def plan(
        self, faulty_id: str, artifacts: tuple[Artifact, ...], failed_stage: Stage | None = None
    ) -> RecoveryPlan: ...


class FullRestart:
    def plan(
        self, faulty_id: str, artifacts: tuple[Artifact, ...], failed_stage: Stage | None = None
    ) -> RecoveryPlan:
        if faulty_id not in {artifact.id for artifact in artifacts} and not (
            failed_stage is not None and faulty_id == f"attempt-0:{failed_stage}"
        ):
            raise ValueError("Faulty artifact must belong to the supplied attempt.")
        return RecoveryPlan(("researcher", "planner", "executor"), (), True)


class SelectiveRecovery:
    """Recover the affected suffix of the current linear purchase workflow."""

    def plan(
        self, faulty_id: str, artifacts: tuple[Artifact, ...], failed_stage: Stage | None = None
    ) -> RecoveryPlan:
        by_id = {artifact.id: artifact for artifact in artifacts}
        if faulty_id in by_id:
            stage = by_id[faulty_id].stage
        elif failed_stage is not None and faulty_id == f"attempt-0:{failed_stage}":
            stage = failed_stage
        else:
            raise ValueError("Faulty artifact must belong to the supplied attempt.")
        invalid = {faulty_id}
        while True:
            descendants = {a.id for a in artifacts if invalid.intersection(a.parents)}
            if descendants <= invalid:
                break
            invalid.update(descendants)
        start = STAGES.index(stage)
        # Only an intact prefix can be reused by this linear workflow.
        retained = []
        for prefix_stage in STAGES[:start]:
            matches = [a for a in artifacts if a.stage == prefix_stage and a.id not in invalid]
            if len(matches) != 1:
                raise ValueError("Missing or ambiguous reusable prefix")
            if retained and matches[0].parents != (retained[-1],):
                raise ValueError("Reusable prefix has inconsistent dependencies")
            retained.append(matches[0].id)
        return RecoveryPlan(STAGES[start:], tuple(retained), True)
