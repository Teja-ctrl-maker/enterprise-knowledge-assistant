"use strict";

const get = (id) => document.getElementById(id);
const label = (value) => String(value).replaceAll("_", " ");
const el = (tag, text, style) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (style) node.className = style;
  return node;
};

async function post(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "Request failed");
  return payload;
}

function addReferences(parent, ids) {
  for (const id of ids) {
    const anchor = el("a", " Evidence");
    anchor.href = "#" + id;
    anchor.addEventListener("click", () => {
      const target = get(id)?.closest("details");
      if (target) target.open = true;
    });
    parent.append(anchor);
  }
}

function evidenceCards(evidence) {
  const cards = new Map();
  for (const [id, item] of Object.entries(evidence)) {
    if (!cards.has(item.source_key)) {
      const details = el("details", undefined, "card");
      details.append(el("summary", item.title || item.source_key));
      const link = el("a", "Open original GitLab record");
      if (/^https:\/\/(?:gitlab\.com|handbook\.gitlab\.com|docs\.gitlab\.com)\//.test(item.url)) {
        link.href = item.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        details.append(link);
      }
      cards.set(item.source_key, details);
    }
    const excerpt = el("div");
    excerpt.id = id;
    excerpt.append(el("p", item.original_lines
      ? "Original lines " + item.original_lines.join("–")
      : "Source-level citation", "meta"));
    excerpt.append(el("blockquote", item.text));
    cards.get(item.source_key).append(excerpt);
  }
  return cards.size ? [...cards.values()] : [el("p", "The workflow returned no excerpt citations.")];
}

function draftPreview(card, draft) {
  if (!draft.payload) return;
  card.append(el("p", "External execution is disabled.", "meta"));
  const preview = el("details");
  preview.open = true;
  preview.append(el("summary", "Exact draft preview"), el("pre", JSON.stringify(draft.payload, null, 2)));
  const approve = el("button", "Approve draft for local use");
  approve.type = "button";
  approve.addEventListener("click", async () => {
    approve.disabled = true;
    try {
      const reply = await post("/api/approve", {
        action_id: draft.action_id, payload_sha256: draft.payload_sha256
      });
      approve.replaceWith(el("p", label(reply.status), "meta"));
    } catch (error) {
      approve.disabled = false;
      approve.insertAdjacentElement("afterend", el("p", error.message, "error"));
    }
  });
  card.append(preview, approve);
}

function agentCard(agent, trace) {
  const card = el("article", undefined, "card");
  card.append(el("h3", label(agent.agent)));
  const toolNames = trace.filter((event) => event.agent === agent.agent)
    .map((event) => label(event.tool) + " · " + event.elapsed_ms + " ms");
  card.append(el("p", [label(agent.status), ...toolNames].join(" · "), "meta"));
  for (const finding of agent.findings) {
    const line = el("p", finding.text);
    addReferences(line, finding.evidence);
    card.append(line);
  }
  for (const message of agent.missing) card.append(el("p", message, "meta"));
  if (agent.agent === "search") {
    card.append(el("p", "Search method: " + label(agent.details.method || "unavailable")));
    if (agent.details.source_keys) card.append(el("p", agent.details.source_keys.length + " scoped records"));
    for (const edge of agent.details.relationships || []) {
      card.append(el("p", edge.from + " → " + edge.to, "meta"));
    }
  }
  if (agent.agent === "expert") {
    for (const person of agent.details.candidates || []) {
      const roles = [...new Set(person.activity.map((record) => record.role))];
      const row = el("p", person.username + " · " + roles.join(", "));
      addReferences(row, person.evidence.slice(0, 2));
      card.append(row);
    }
  }
  if (agent.details.verdict) card.append(el("p", label(agent.details.verdict)));
  if (agent.agent === "analytics" && agent.details.severity) {
    card.append(el("p", agent.details.total + " incidents in the selected snapshot and scope"));
    const counts = el("ul");
    for (const [severity, total] of Object.entries(agent.details.severity)) {
      counts.append(el("li", severity + ": " + total));
    }
    card.append(counts);
  }
  if (agent.agent === "action") draftPreview(card, agent.details);
  return card;
}

get("query").addEventListener("submit", async (event) => {
  event.preventDefault();
  get("submit").disabled = true;
  get("status").className = "";
  get("status").textContent = "Running workflow against the local snapshot…";
  get("workspace").hidden = true;
  try {
    const body = {question: get("question").value, workflow: get("workflow").value, strategy: get("strategy").value};
    if (get("project").value) body.project = Number(get("project").value);
    const result = await post("/api/run", body);
    get("agents").replaceChildren(...result.agents.map((agent) => agentCard(agent, result.trace)));
    get("evidence").replaceChildren(...evidenceCards(result.evidence));
    get("status").textContent = label(result.workflow) + " · " + label(result.status) + " · " + result.elapsed_ms + " ms";
    get("workspace").hidden = false;
  } catch (error) {
    get("status").textContent = error.message;
    get("status").className = "error";
  } finally {
    get("submit").disabled = false;
  }
});

for (const button of document.querySelectorAll("[data-question]")) {
  button.addEventListener("click", () => {
    get("question").value = button.dataset.question;
    get("workflow").value = "auto";
    get("question").focus();
  });
}
