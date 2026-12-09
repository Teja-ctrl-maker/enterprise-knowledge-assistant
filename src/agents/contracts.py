"""Shared contracts for scoped tasks, evidence, and workflow results."""

from dataclasses import dataclass, field
import json

from src.database.load_gitlab import ROOT
from src.retrieval.search_gitlab import KINDS


WORKFLOWS = ("auto", "search", "incident", "onboarding", "architecture", "discovery",
             "summary", "expert", "compliance", "action", "analytics")
STRATEGIES = ("keyword", "semantic", "hybrid")
PROJECTS = (7444821, 278964)
SETTINGS = json.loads((ROOT / "config/agents.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class UserRequest:
    question: str
    workflow: str = "auto"
    strategy: str = "keyword"
    kinds: tuple[str, ...] | None = None
    excluded: tuple[str, ...] = ()
    project: int | None = None

    def __post_init__(self):
        if not isinstance(self.question, str) or not self.question.strip() or len(self.question) > 500 or "\x00" in self.question:
            raise ValueError("Enter a question of 1 to 500 characters")
        if self.workflow not in WORKFLOWS or self.strategy not in STRATEGIES:
            raise ValueError("Unsupported workflow or search strategy")
        if self.project is not None and self.project not in PROJECTS:
            raise ValueError("Project is outside the approved GitLab snapshot")
        for values, name in ((self.kinds, "source kinds"), (self.excluded, "exclusions")):
            if values is not None and (not isinstance(values, (list, tuple))
                                       or len(values) > 30 or any(not isinstance(x, str) for x in values)):
                raise ValueError(f"Invalid {name}")
        if self.kinds is not None and not set(self.kinds).issubset(KINDS):
            raise ValueError("Unknown source kind")

    @property
    def scope(self):
        return {"kinds": self.kinds, "excluded": self.excluded, "project": self.project}


@dataclass(frozen=True)
class Finding:
    text: str
    evidence: tuple[str, ...] = ()
    kind: str = "quote"


@dataclass(frozen=True)
class Task:
    agent: str
    objective: str
    after: tuple[str, ...] = ()
    tool_budget: int = 1


@dataclass
class AgentResult:
    agent: str
    status: str = "complete"
    findings: list[Finding] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)


def validate_result(result, agent, registry):
    if result.agent != agent or result.status not in {"complete", "partial", "blocked", "failed"}:
        raise ValueError("Invalid agent status")
    for finding in result.findings:
        if finding.kind not in {"quote", "derived", "recommendation", "limitation"} or not finding.text.strip():
            raise ValueError("Invalid finding")
        if any(ref not in registry for ref in finding.evidence):
            raise ValueError("Finding refers to unknown evidence")
        if finding.kind in {"quote", "derived"} and not finding.evidence:
            raise ValueError("A factual finding is missing evidence")
        if finding.kind == "quote" and not any(finding.text in registry[ref]["text"] for ref in finding.evidence):
            raise ValueError("Quoted finding did not match the source evidence")
