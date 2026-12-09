"""Run a bounded, dependency-checked GitLab workflow and expose its evidence."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json
import re
import subprocess
from threading import Lock
from time import monotonic
from uuid import uuid4

from src.agents.actions import DraftBoard
from src.agents.contracts import AgentResult, SETTINGS, STRATEGIES, Task, UserRequest, WORKFLOWS, validate_result
from src.agents.model import select_quotes
from src.agents.specialists import AGENTS, facts, related_evidence
from src.retrieval.hybrid import retrieve
from src.retrieval.search_gitlab import KINDS


def make_plan(request):
    intent = request.workflow
    text = request.question.casefold()
    if intent == "auto":
        if re.search(r"\b(?:draft|create|post|assign|send|preview|generate (?:an? )?checklist)\b", text):
            intent = "action"
        elif re.search(r"\b(?:how many|count|breakdown)\b.*\bincidents\b", text):
            intent = "analytics"
        elif re.search(r"\b(?:investigate|root cause analysis|outage report)\b", text):
            intent = "incident"
        elif re.search(r"\b(?:compliance|compliant|violat\w*|is .{2,100} allowed)\b", text):
            intent = "compliance"
        elif re.search(r"\b(?:experts?|contributors?|who worked on|responsible teams?)\b", text):
            intent = "expert"
        elif "onboarding" in text:
            intent = "onboarding"
        elif "architecture" in text or "component dependencies" in text:
            intent = "architecture"
        elif re.search(r"\b(?:summari[sz]\w*|summary|compare|timeline)\b", text):
            intent = "summary"
        elif re.search(r"\b(?:discover|related resources)\b", text):
            intent = "discovery"
        else:
            intent = "search"

    if intent in {"analytics", "compliance"}:
        return intent, [Task(intent, "Run a scoped database count" if intent == "analytics" else "Locate applicable public requirements")]
    plan = [Task("search", "Retrieve scoped and verified GitLab evidence",
                 tool_budget=2 if intent in {"incident", "architecture", "discovery"} else 1)]
    if intent in {"incident", "onboarding", "architecture", "discovery", "summary"}:
        plan.append(Task("summary", f"Organize the evidence for {intent}", ("search",)))
    if intent == "expert" or (intent in {"incident", "discovery"} and re.search(r"\b(?:experts?|contributors?|teams?)\b", text)):
        plan.append(Task("expert", "Rank public contributors against relevant records", ("search",)))
    if intent == "action" or (intent in {"incident", "onboarding"} and re.search(r"\b(?:policy|escalation|requirements)\b", text)):
        plan.append(Task("compliance", "Retrieve relevant public policy requirements"))
    if intent == "action":
        plan.append(Task("action", "Prepare an exact local preview", ("search", "compliance")))
    return intent, plan


def plan_layers(tasks):
    remaining = {task.agent: task for task in tasks}
    if len(remaining) != len(tasks) or any(task.agent not in AGENTS for task in tasks):
        raise ValueError("Execution plan contains invalid or reused agents")
    completed = set()
    layers = []
    while remaining:
        ready = [task for task in remaining.values() if set(task.after).issubset(completed)]
        if not ready:
            raise ValueError("Execution plan has a cycle or missing dependency")
        layers.append(ready)
        for task in ready:
            completed.add(task.agent)
            del remaining[task.agent]
    return layers


class Execution:
    def __init__(self, board, plan, intent="search"):
        self.id = uuid4().hex
        self.start = monotonic()
        self.intent = intent
        self.evidence = {}
        self.tools = []
        self.calls = {}
        self.limits = {task.agent: task.tool_budget for task in plan}
        self.lock = Lock()
        self.allowed = {
            ("search", "retrieve"): self.read,
            ("search", "related"): related_evidence,
            ("summary", "select_quotes"): select_quotes,
            ("compliance", "retrieve"): self.read,
            ("expert", "facts"): facts,
            ("analytics", "facts"): facts,
            ("action", "draft"): board.add,
        }

    @staticmethod
    def read(question, scope, strategy):
        result = retrieve(question, strategy=strategy, **scope)
        return result

    def use(self, agent, tool, *args, **kwargs):
        if (agent, tool) not in self.allowed:
            raise ValueError("Agent is not authorized to invoke the tool")
        with self.lock:
            limits = SETTINGS["execution"]
            if (monotonic() - self.start >= limits["wall_seconds"] or len(self.tools) >= limits["maximum_tools"]
                    or self.calls.get(agent, 0) >= self.limits[agent]):
                raise TimeoutError("Workflow or agent tool budget exhausted")
            self.calls[agent] = self.calls.get(agent, 0) + 1
            event = {"agent": agent, "tool": tool, "status": "running"}
            self.tools.append(event)
        start = monotonic()
        try:
            value = self.allowed[agent, tool](*args, **kwargs)
        except Exception:
            event["status"] = "failed"
            raise
        else:
            event["status"] = "complete"
            return value
        finally:
            event["elapsed_ms"] = round((monotonic() - start) * 1000)

    def register(self, results):
        refs = []
        with self.lock:
            for row in results:
                for excerpt in row["excerpts"]:
                    seed = f"{row['source_key']}\0{excerpt['original_lines']}\0{excerpt['text']}"
                    ref = "E-" + sha256(seed.encode("utf-8")).hexdigest()[:16]
                    self.evidence[ref] = {**{key: row[key] for key in
                                             ("source_key", "kind", "title", "url", "origin", "version", "collected_at", "locator")},
                                          **excerpt}
                    refs.append(ref)
        return list(dict.fromkeys(refs))


def run_agent(task, ctx, request, prior):
    if any(prior[dependency].status in {"failed", "blocked"} for dependency in task.after):
        return AgentResult(task.agent, "blocked", missing=["An upstream dependency could not complete."])
    try:
        result = AGENTS[task.agent](ctx, request, prior)
        validate_result(result, task.agent, ctx.evidence)
        return result
    except (subprocess.TimeoutExpired, TimeoutError):
        return AgentResult(task.agent, "failed", missing=["The tool reached its execution time limit."],
                           details={"error_class": "timeout"})
    except (OSError, subprocess.CalledProcessError, ImportError):
        return AgentResult(task.agent, "failed", missing=["A required local service or model is unavailable."],
                           details={"error_class": "local_dependency"})
    except (ValueError, KeyError):
        return AgentResult(task.agent, "failed", missing=["The task input or evidence did not pass validation."],
                           details={"error_class": "validation"})


class Workflow:
    def __init__(self):
        self.drafts = DraftBoard()

    def execute(self, request):
        intent, plan = make_plan(request)
        ctx = Execution(self.drafts, plan, intent)
        results = {}
        for ready in plan_layers(plan):
            prior = dict(results)
            if len(ready) == 1:
                result = run_agent(ready[0], ctx, request, prior)
                results[result.agent] = result
            else:
                with ThreadPoolExecutor(max_workers=min(SETTINGS["execution"]["parallel_workers"], len(ready))) as pool:
                    futures = [pool.submit(run_agent, task, ctx, request, prior) for task in ready]
                    results.update((task.agent, future.result()) for task, future in zip(ready, futures))
        states = {r.status for r in results.values()}
        overall = "failed" if states == {"failed"} else "partial" if states != {"complete"} else "complete"
        return {
            "execution_id": ctx.id, "workflow": intent, "status": overall,
            "plan": [asdict(task) for task in plan], "agents": [asdict(results[t.agent]) for t in plan],
            "evidence": ctx.evidence, "trace": ctx.tools, "elapsed_ms": round((monotonic() - ctx.start) * 1000),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--workflow", choices=WORKFLOWS, default="auto")
    parser.add_argument("--strategy", choices=STRATEGIES, default="keyword")
    parser.add_argument("--kind", choices=KINDS, action="append")
    parser.add_argument("--project", type=int)
    parser.add_argument("--exclude-source", action="append", default=[])
    args = parser.parse_args()
    try:
        request = UserRequest(args.question, args.workflow, args.strategy, args.kind, args.exclude_source, args.project)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    result = Workflow().execute(request)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    raise SystemExit(1 if result["status"] == "failed" else 0)


if __name__ == "__main__":
    main()
