"""Independent search, summary, expert, policy, action, and analytics logic."""

from collections import defaultdict
from datetime import date, datetime, timezone
import json
import os
import re
import subprocess

from src.agents.contracts import AgentResult, Finding, SETTINGS
from src.database.load_gitlab import ROOT, connection
from src.retrieval.search_gitlab import query_database, render_evidence, tokens


REQUIREMENT = re.compile(r"\b(?:must(?: not)?|required|prohibited|should|recommended)\b", re.I)
ADVISORY = re.compile(r"\b(?:should|recommended)\b", re.I)
IMPACT_TIME = re.compile(r"\|\s*Impact (Start|End) Time\s*\|\s*([^|]+)", re.I)
REPORTED_DURATION = re.compile(r"\|\s*Total Duration\s*\|\s*(\d+)\s+hours?,\s*(\d+)\s+minutes?", re.I)


def facts(mode, scope, *, keys=None, from_date=None, until_date=None):
    if mode not in {"contributors", "incidents", "related"} or (mode in {"contributors", "related"} and not keys):
        raise ValueError("A predefined facts query and valid source keys are required")
    dsn, env = connection("app_user")
    env["GITLAB_AGENT_FACTS"] = json.dumps({**scope, "mode": mode, "keys": keys,
                                           "from_date": from_date, "until_date": until_date})
    output = subprocess.check_output(
        ["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}",
         "--file", str(ROOT / "database/agent_facts.sql")],
        cwd=ROOT, env=env, encoding="utf-8", timeout=12,
    )
    return json.loads(output)


def related_evidence(question, keys, scope):
    links = facts("related", scope, keys=keys)["related"]
    targets = list(dict.fromkeys(link["to"] for link in links if link["to"] not in keys))[:4]
    if not targets:
        return {"results": [], "relationships": []}
    hydrated, parts = query_database(question, **scope, mode="keys", included=targets)
    result = render_evidence(question, hydrated, parts)
    included = {*keys, *(item["source_key"] for item in result["results"])}
    result["relationships"] = [link for link in links if link["from"] in included and link["to"] in included]
    return result


def search_agent(ctx, request, results):
    found = ctx.use("search", "retrieve", request.question, request.scope, request.strategy)
    if found["results"] and ctx.intent in {"incident", "architecture", "discovery"}:
        expanded = ctx.use("search", "related", request.question,
                           [item["source_key"] for item in found["results"]], request.scope)
        found["results"].extend(expanded["results"])
        edge_keys = {(edge["from"], edge["to"], edge["type"]) for edge in found["relationships"]}
        found["relationships"].extend(edge for edge in expanded["relationships"]
                                      if (edge["from"], edge["to"], edge["type"]) not in edge_keys)
    refs = ctx.register(found["results"])
    missing = {
        "no_evidence": ["No matching source is available within this scope."],
        "notes_unavailable": ["The snapshot contains no collected note bodies."],
        "ambiguous_reference": ["Specify the GitLab project for the identifier."],
    }.get(found["status"], [])
    return AgentResult("search", "partial" if missing else "complete", missing=missing, details={
        "method": found["method"], "retrieval_status": found["status"], "citations": refs,
        "source_keys": [item["source_key"] for item in found["results"]],
        "relationships": found["relationships"],
    })


def duration_conflict(refs, registry):
    grouped = defaultdict(list)
    for ref in refs:
        grouped[registry[ref]["source_key"]].append(ref)
    for source_refs in grouped.values():
        text = "\n".join(registry[ref]["text"] for ref in source_refs)
        values = {field.casefold(): stamp.strip() for field, stamp in IMPACT_TIME.findall(text)}
        reported = REPORTED_DURATION.search(text)
        if set(values) != {"start", "end"} or not reported:
            continue
        try:
            start, end = (datetime.strptime(values[v], "%a, %d %b %Y %H:%M:%S UTC") for v in ("start", "end"))
        except ValueError:
            continue
        actual = (end - start).total_seconds() / 60
        stated = int(reported[1]) * 60 + int(reported[2])
        if actual >= 0 and actual.is_integer() and actual != stated:
            support = tuple(ref for ref in source_refs if IMPACT_TIME.search(registry[ref]["text"])
                            or REPORTED_DURATION.search(registry[ref]["text"]))
            return Finding(f"The source reports {stated // 60} h {stated % 60} min. "
                           f"Its listed UTC endpoints span {int(actual) // 60} h {int(actual) % 60} min.",
                           support, "derived")
    return None


def summarize_agent(ctx, request, results):
    refs = results["search"].details["citations"]
    words = set(tokens(request.question))
    selected = []
    for ref in refs:
        evidence = ctx.evidence[ref]
        lines = [line for line in evidence["text"].splitlines()
                 if len(line.strip()) >= 28 and not line.startswith("#")]
        ranked = sorted(lines, key=lambda line: (-len(words.intersection(tokens(line))), len(line)))
        if ranked:
            line = ranked[0][:440].strip()
            selected.append((len(words.intersection(tokens(line))), ref, line))
    findings = []
    readings = defaultdict(int)
    for _, ref, line in sorted(selected, key=lambda entry: -entry[0]):
        key = ctx.evidence[ref]["source_key"]
        if readings[key] < 2 and len(findings) < 6:
            findings.append(Finding(line, (ref,)))
            readings[key] += 1
    conflict = duration_conflict(refs, ctx.evidence)
    if conflict:
        findings.insert(0, conflict)
    missing = list(results["search"].missing)
    if re.search(r"\b(?:distinct (?:people|users)|individual users)\b", request.question, re.I) and any(
            "workflows" in ctx.evidence[ref]["text"].casefold() for ref in refs):
        missing.append("A workflow count cannot establish the number of distinct people.")
    headings = {
        "incident": {"impact": r"\bimpact|affected\b", "timeline": r"\bUTC|timeline\b",
                     "mitigation": r"\bmitigat\w*|restor\w*|rollback\b",
                     "documented_cause": r"\broot cause\b", "follow_ups": r"\bcorrective action|follow.up\b"},
        "onboarding": {"general_tasks": r"\bonboarding issue|template\b",
                       "role_specific": r"\bteam.specific|role.specific|department\b",
                       "security": r"\bsecurity|access request|entitlement\b"},
        "architecture": {"components": r"\bcomponent|architecture\b",
                         "dependencies": r"\bdepend\w*|connect\w*|integrat\w*\b",
                         "configuration": r"\bconfigur\w*|deploy\w*\b"},
    }.get(ctx.intent, {})
    sections = {name: [ref for ref in refs if re.search(pattern, ctx.evidence[ref]["text"], re.I)][:4]
                for name, pattern in headings.items()}
    model = {"method": "extractive", "conflicting_duration": bool(conflict), "sections": sections}
    if ctx.intent == "incident":
        model["historical_limit"] = "Historical records cannot diagnose a current incident on their own."
    if ctx.intent == "onboarding" and not sections["role_specific"]:
        missing.append("No role-specific onboarding procedure was present in the returned excerpts.")
    if findings and os.environ.get("GITLAB_LOCAL_CHAT_MODEL"):
        try:
            selected = ctx.use("summary", "select_quotes", request.question, [finding.text for finding in findings])
            if selected:
                order = list(dict.fromkeys([*selected["order"], *range(len(findings))]))
                findings = [findings[index] for index in order]
                model["local_model"] = {"name": selected["model"], "usage": selected["usage"]}
        except (OSError, ValueError, KeyError):
            model["local_model"] = {"status": "unavailable_used_extractive_order"}
    if not findings and not missing:
        missing.append("There is no verified excerpt to summarize in this scope.")
    return AgentResult("summary", "partial" if missing else "complete", findings, missing, model)


def expert_agent(ctx, request, results):
    search = results["search"].details
    keys = search["source_keys"]
    if not keys:
        return AgentResult("expert", "partial", missing=["No scoped records support contributor recommendations."])
    data = ctx.use("expert", "facts", "contributors", request.scope, keys=keys)
    groups = defaultdict(list)
    for row in data["activity"]:
        groups[row["public_username"]].append(row)
    candidates = []
    for username, activity in groups.items():
        relevance = max(1 / (keys.index(row["source_key"]) + 1) for row in activity)
        merges = {row["source_key"] for row in activity
                  if row["merge_state"] == "merged" and row["role"] in {"author", "reviewer", "merger"}}
        incidents = {row["source_key"] for row in activity if row["kind"] in {"incident", "incident_review"}}
        latest = max((row["updated_at"] for row in activity if row["updated_at"]), default=None)
        snapshot_date = re.search(r"\d{4}-\d{2}-\d{2}", data["snapshot"]["snapshot_id"])
        age_days = ((date.fromisoformat(snapshot_date[0]) - datetime.fromisoformat(latest).date()).days
                    if latest and snapshot_date else None)
        features = {"relevance": relevance, "merged_contributions": min(len(merges) / 2, 1),
                    "incident_involvement": min(len(incidents) / 2, 1),
                    "recency": 1 / (1 + max(0, age_days) / 365) if age_days is not None else 0,
                    "documented_ownership": None}
        score = sum((features[label] or 0) * weight for label, weight in SETTINGS["expert_weights"].items())
        evidence = [ref for ref in search["citations"] if ctx.evidence[ref]["source_key"] in
                    {row["source_key"] for row in activity}]
        candidates.append({"username": username, "score": round(score, 4), "features": features,
                           "updated_at": latest, "activity": activity, "evidence": evidence})
    ranked = sorted(candidates, key=lambda entry: (-entry["score"], entry["username"]))[:5]
    return AgentResult("expert", "complete" if ranked else "partial",
                       missing=["Current team ownership and individual availability are unavailable in this snapshot."],
                       details={"candidates": ranked, "candidate_source": "documented public GitLab activity"})


def compliance_agent(ctx, request, results):
    if request.kinds is not None and "handbook" not in request.kinds:
        return AgentResult("compliance", "partial", missing=["Handbook policy evidence is outside this scope."],
                           details={"verdict": "insufficient_evidence", "requirements": []})
    scope = {**request.scope, "kinds": ["handbook"]}
    found = ctx.use("compliance", "retrieve", request.question, scope, request.strategy)
    refs = ctx.register(found["results"])
    terms = set(tokens(request.question))
    requirements, seen = [], set()
    for ref in refs:
        for line in ctx.evidence[ref]["text"].splitlines():
            line = line.strip()
            if line not in seen and REQUIREMENT.search(line) and terms.intersection(tokens(line)):
                seen.add(line)
                requirements.append({"text": line, "evidence": ref, "assessment": "unknown",
                                     "classification": "advisory" if ADVISORY.search(line) else "candidate_requirement"})
            if len(requirements) >= 8:
                break
        if len(requirements) >= 8:
            break
    verdict = "requires_human_review" if requirements else "insufficient_evidence"
    findings = [Finding(entry["text"], (entry["evidence"],)) for entry in requirements]
    return AgentResult("compliance", "partial", findings,
                       ["Policy applicability and fulfillment require supporting facts or human review."],
                       {"verdict": verdict, "requirements": requirements})


def action_agent(ctx, request, results):
    text = request.question
    external = bool(re.search(r"\b(?:create|post|assign|add labels?|send|execute)\b", text, re.I)
                    and not re.search(r"\b(?:draft|preview|suggest|recommend)\b", text, re.I))
    operation = ("comment" if re.search(r"\bcomments?\b", text, re.I) else
                 "checklist" if re.search(r"\bchecklist\b", text, re.I) else
                 "report" if re.search(r"\breport\b", text, re.I) else "issue")
    refs = results["search"].details["citations"][:4]
    payload = {"operation": operation, "target_project": request.project, "request": text,
               "policy_assessment": results["compliance"].details["verdict"],
               "support": [{"url": ctx.evidence[ref]["url"], "excerpt": ctx.evidence[ref]["text"]} for ref in refs]}
    preview = ctx.use("action", "draft", payload, external)
    return AgentResult("action", "blocked" if external else "complete",
                       missing=["External execution requires an authorized target and a separate write integration."] if external else [],
                       details=preview)


def analytics_agent(ctx, request, results):
    endpoints = re.findall(r"\b20[0-9]{2}-[0-9]{2}-[0-9]{2}\b", request.question)
    start, until = (endpoints + [None, None])[:2]
    for value in endpoints:
        date.fromisoformat(value)
    if len(endpoints) > 2 or (start and until and start >= until):
        raise ValueError("Provide an increasing UTC start date and exclusive end date")
    data = ctx.use("analytics", "facts", "incidents", request.scope, from_date=start, until_date=until)
    counts = data["severity"]
    return AgentResult("analytics", details={"kind": "native_incident_counts_by_severity",
                      "severity": counts, "total": sum(counts.values()), "snapshot": data["snapshot"],
                      "utc_start_inclusive": start, "utc_end_exclusive": until})


AGENTS = {"search": search_agent, "summary": summarize_agent, "expert": expert_agent,
          "compliance": compliance_agent, "action": action_agent, "analytics": analytics_agent}
