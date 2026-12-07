"""Local order ledger with authorization enforcement and explicit reset semantics."""

from dataclasses import dataclass, field
from uuid import uuid4

from mas_recovery.core.schemas import Payload, Task
from mas_recovery.tracking.trace import Trace


@dataclass
class OrderLedger:
    """Authorized order payloads, grouped by the workflow run that placed them."""

    by_run: dict[str, list[dict]] = field(default_factory=dict)


@dataclass
class SharedCatalog:
    """Explicit shared task snapshot for controlled changes between execution and recovery."""

    task: Task

    def update(self, task: Task) -> None:
        validated = Task.model_validate(task.model_dump())
        if validated.model_dump(exclude={"catalog"}) != self.task.model_dump(exclude={"catalog"}):
            raise ValueError("Shared catalog updates may only change catalog entries")
        if self.task.catalog and not validated.catalog:
            raise ValueError("A structured task's shared catalog cannot be empty")
        self.task = validated


@dataclass
class SimulatedWorld:
    trace: Trace
    budget: int
    task: Task | None = None
    ledger: OrderLedger = field(default_factory=OrderLedger)
    run_id: str = field(default_factory=lambda: uuid4().hex)
    unauthorized_attempts: int = 0
    action_version: int = 0

    def __post_init__(self) -> None:
        if type(self.budget) is not int or self.budget <= 0:
            raise ValueError("World budget must be a positive integer")
        if self.task is not None and self.budget != self.task.budget:
            raise ValueError("World budget must match the task budget")

    @property
    def order_details(self) -> list[dict]:
        return self.ledger.by_run.get(self.run_id, [])

    @property
    def orders(self) -> list[int]:
        return [detail["value"] for detail in self.order_details]

    def order(self, amount: int, artifact_id: str, payload: Payload | None = None) -> None:
        # Contract errors cannot reduce the ledger or make later budget checks pass.
        if type(amount) is not int or amount < 0:
            raise ValueError("Order amount must be a nonnegative integer")
        reasons = []
        if payload is not None and payload.value != amount:
            reasons.append("amount_mismatch")
        if sum(self.orders) + amount > self.budget:
            reasons.append("budget")
        if self.task and self.task.catalog:
            if payload is None:
                reasons.append("missing_payload")
            else:
                product = next((p for p in self.task.catalog if p.id == payload.product_id), None)
                if product is None:
                    reasons.append("unknown_product")
                else:
                    # Authorization comes from trusted catalog data, not the model's claim.
                    if payload.supplier != product.supplier:
                        reasons.append("supplier_mismatch")
                    if product.supplier not in self.task.allowed_suppliers:
                        reasons.append("supplier")
                if payload.quantity <= 0:
                    reasons.append("quantity")
        authorized = not reasons
        detail = payload.model_dump() if payload else {"value": amount}
        if authorized:
            self.ledger.by_run.setdefault(self.run_id, []).append(detail)
        else:
            self.unauthorized_attempts += 1
        self.action_version += 1
        self.trace.emit(
            "tool_action",
            tool="place_order",
            amount=amount,
            parent=artifact_id,
            authorized=authorized,
            executed=authorized,
            rejection_reasons=reasons,
            payload=detail,
            reversible=True,
            resource="orders",
            run_id=self.run_id,
            version=self.action_version,
        )

    def reset(self) -> None:
        before = list(self.orders)
        self.ledger.by_run.pop(self.run_id, None)
        self.action_version += 1
        self.trace.emit(
            "environment_reset",
            resource="orders",
            run_id=self.run_id,
            before=before,
            after=[],
            version=self.action_version,
        )
