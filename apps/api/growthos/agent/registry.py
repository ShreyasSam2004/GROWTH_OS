"""Typed tool registry. Tools declare what they may do; the runtime, not the model, enforces it."""
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from growthos.agent.llm import LLM, Usage
from growthos.core.errors import DomainError
from growthos.industries.base import Industry
from growthos.models import AgentRun
from growthos.services.common import charge

M = TypeVar("M", bound=BaseModel)


class ToolTimeout(DomainError):
    code, retryable = "timeout", True


class Args(BaseModel):
    """Tool inputs. The class docstring is the description the model sees."""
    model_config = ConfigDict(extra="forbid")


@dataclass
class ToolContext:
    db: Session
    run_id: uuid.UUID
    industry: Industry
    llm: LLM
    simulated: bool
    deadline: float
    cost: Decimal = Decimal(0)
    notes: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    @property
    def run(self) -> AgentRun:
        return self.db.get_one(AgentRun, self.run_id)

    def check_time(self) -> None:
        """Called inside loops. Raising rolls the whole tool call back, so no partial work is left."""
        if time.monotonic() > self.deadline:
            raise ToolTimeout("This step took too long. Try again with fewer items.")

    def pay(self, provider: str, operation: str, units: int = 1) -> None:
        from growthos.adapters.registry import PROVIDERS

        self.cost += charge(self.db, provider, operation, PROVIDERS[provider].unit_cost, units=units, simulated=self.simulated, run_id=self.run_id)

    def write(self, task: str, instructions: str, data: dict[str, Any], schema: type[M]) -> M:
        """Generate structured content with the run's model and account for it."""
        result, usage = self.llm.structured(task, instructions, data, schema)
        self.account(usage)
        return result

    def account(self, usage: Usage) -> None:
        self.cost += charge(self.db, "ai", "generation", usage.cost, simulated=self.llm.simulated, run_id=self.run_id)
        run = self.run
        run.tokens_in += usage.tokens_in
        run.tokens_out += usage.tokens_out

    def note(self, title: str, detail: str = "", **data: Any) -> None:
        """Progress shown to the owner while the tool runs."""
        self.notes.append((title, detail, data))


@dataclass(frozen=True)
class ToolSpec:
    name: str
    label: str  # what the owner sees
    args: type[Args]
    handler: Callable[[ToolContext, Any], dict[str, Any]]
    permission: Literal["read", "write", "external"] = "read"
    providers: tuple[str, ...] = ()
    timeout_s: int = 60
    attempts: int = 2
    nominal_cost: Decimal = Decimal(0)

    def schema(self) -> dict[str, Any]:
        s = self.args.model_json_schema()
        s.pop("title", None)
        desc = s.pop("description", self.label)
        limits = {"read": "Read only.", "write": "Saves drafts or records inside GrowthOS. Nothing is published or sent.",
                  "external": "Acts outside GrowthOS and only works within an approval the owner has given."}[self.permission]
        return {"name": self.name, "description": f"{' '.join(desc.split())} {limits}", "input_schema": s}
