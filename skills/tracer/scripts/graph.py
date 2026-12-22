"""Append-only research graph. The same reducer validates reads and writes."""
import fcntl
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

CODES = {
    "research": "R", "methodology": "M", "question": "Q", "hypothesis": "H", "verification": "V",
    "finding": "F", "synthesis": "S", "review": "RV", "conclusion": "C", "limitation": "L",
}
RELATIONS = (
    "plans", "decomposes", "proposes", "tests", "supports", "contradicts", "derives_from",
    "synthesizes", "reviews", "supersedes", "limits",
)
STATUSES = ("pending", "active", "completed", "abandoned", "blocked")
OUTCOMES = ("confirmed", "partially_confirmed", "refuted", "inconclusive")
INTENT = ("task", "purpose")
STEP_TEXT = (*INTENT, "result")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def nonempty(value):
    return isinstance(value, str) and value.strip()


def initial_node(node_id, parent, kind, author):
    return dict(id=node_id, parent=parent, type=kind, author=author, status="active",
                outcome=None, title="", detail="", relations=[], evidence=[])


class Graph:
    def __init__(self):
        self.trace_id = None
        self.nodes = {}
        self.agents = {"A1": dict(id="A1", parent=None, scope="R1", context=[])}
        self.counts = {}
        self.events = []
        self.finished = False

    def get(self, node_id):
        require(node_id in self.nodes, f"Unknown node ID {node_id}")
        return self.nodes[node_id]

    def show(self, node_id):
        node = self.get(node_id)
        incoming = [dict(type=rel["type"], source=other["id"])
                    for other in self.nodes.values() for rel in other["relations"]
                    if rel["target"] == node_id]
        return dict(node, incoming=incoming)

    def check_scope(self, agent, node_id):
        require(agent in self.agents, f"Unknown agent {agent}")
        scope = self.agents[agent]["scope"]
        require(node_id == scope or node_id.startswith(scope + "."),
                f"Node {node_id} is outside branch {scope} assigned to {agent}")

    def next_id(self, parent, kind):
        if not self.nodes:
            require(parent is None and kind == "research", "The first node must be R1")
            return "R1"
        require(self.get(parent)["type"] != "methodology", "The methodology node cannot have children")
        require(kind in CODES and kind != "research", f"Invalid node type {kind}")
        number = self.counts.get((parent, kind), 0) + 1
        return f"{parent}.{CODES[kind]}{number}"

    def _delegate(self, agent, data):
        require(data["id"] == f"A{len(self.agents)+1}" and data["parent"] == agent,
                "Invalid agent delegation")
        require(self.get(data["scope"])["type"] != "methodology", "The methodology node cannot be delegated")
        self.check_scope(agent, data["scope"])
        require(isinstance(data["context"], list), "Invalid delegation context")
        for ref in data["context"]:
            self.get(ref)
        self.agents[data["id"]] = data

    def _step_text(self, node, action):
        """Check intent and results on both append and replay, including delegated work."""
        for field in STEP_TEXT:
            if field in node:
                require(nonempty(node[field]), f"{field} must contain text")
        kind = node["type"]
        if kind == "methodology":
            require("result" not in node and node.get("task", node["detail"]) == node["detail"],
                    "The methodology must contain only the initial plan, with no result")
        old = self.nodes.get(node["id"])
        root = self.nodes.get("R1", {})
        # A legacy run may finish with a newly recorded result. Do not invent
        # a retrospective task or purpose just to complete those older steps.
        if not ("task" in root or any(k in node for k in INTENT) or (old and "task" in old)):
            if "result" in node:
                require(action != "create" and node["status"] in ("completed", "blocked", "abandoned"),
                        "Record the result when closing the step")
            return
        if kind == "methodology":
            require(all(k in node for k in INTENT), "The methodology requires a plan and its purpose")
            return
        require(all(field in node for field in INTENT), "Provide both --task and --purpose")
        if old:
            if "task" not in old:
                require(kind == "research" and len(self.nodes) == len(self.agents) == 1
                        and action == "update", "You cannot add a task after work has started")
            else:
                require(all(old[k] == node[k] for k in INTENT),
                        "The task and purpose are fixed. Create another step for a new task.")
        if "result" in node:
            require(node["status"] in ("completed", "blocked", "abandoned"),
                    "An open step cannot have a result")
            require(action != "create" or kind in ("finding", "limitation"),
                    "Create the step with a task and purpose first. Use update to record the result.")
        if node["status"] == "completed" and kind != "research":
            require("result" in node, "Provide --result to complete the step")
        if kind == "research":
            require(action == "finish" or ("result" not in node and node["status"] != "completed"),
                    "Record the research result with stop --result")

    def _node(self, agent, action, node):
        key = node["id"]
        self.check_scope(agent, key)
        if node["type"] == "methodology":
            require(action == "create" and agent == "A1" and key == "R1.M1"
                    and len(self.nodes) == 1 and len(self.agents) == 1,
                    "Record the methodology once, at the start of the trace")
            require(nonempty(node["detail"]) and node["status"] == "completed"
                    and node["outcome"] is None and not node["evidence"]
                    and node["relations"] == [dict(type="plans", target="R1")],
                    "The methodology requires a plan without a result")
        if action == "create":
            require(key == self.next_id(node["parent"], node["type"]) and node["author"] == agent,
                    f"Invalid ID or author for node {key}")
        else:
            old = self.get(key)
            for field in ("parent", "type", "author"):
                require(node[field] == old[field], f"Cannot change {field} on node {key}")
            for field in ("relations", "evidence"):
                require(node[field][:len(old[field])] == old[field], "Evidence and relations cannot be removed")
            if action == "finish":
                require(agent == "A1" and key == "R1" and node["status"] == "completed",
                        "Only the lead agent can close the trace")
        require(nonempty(node["title"]) and isinstance(node["detail"], str), "Missing title or description")
        if "short_title" in node:
            require(nonempty(node["short_title"]), "The short title must contain text")
        require(node["status"] in STATUSES, "Unknown status")
        require(node["outcome"] is None or node["outcome"] in OUTCOMES, "Unknown outcome")
        self._step_text(node, action)
        require(isinstance(node["evidence"], list) and isinstance(node["relations"], list),
                "Invalid evidence or relations")
        for evidence in node["evidence"]:
            require(nonempty(evidence["source"]) and nonempty(evidence["note"]),
                    "Evidence requires both a source and a finding")
        seen = set()
        for rel in node["relations"]:
            pair = rel["type"], rel["target"]
            require(pair[0] in RELATIONS and pair[1] != key and pair not in seen,
                    f"Invalid or duplicate relation {pair}")
            target = self.get(pair[1])
            require(pair[0] != "plans" or node["type"] == "methodology",
                    "Only the methodology node can use the plans relation")
            require(target["type"] != "methodology", "The methodology node provides context only")
            seen.add(pair)
        if action == "create":
            counter = (node["parent"], node["type"])
            self.counts[counter] = self.counts.get(counter, 0) + 1
        self.nodes[key] = node

    def apply(self, event):
        require(not self.finished, "The trace is closed")
        require(event["seq"] == len(self.events) + 1, "Event sequence numbers must be consecutive")
        require(datetime.fromisoformat(event["at"]).tzinfo is not None, "Timestamp is missing a time zone")
        if not self.events:
            require(nonempty(event["trace_id"]), "Missing trace ID")
            self.trace_id = event["trace_id"]
        require(event["trace_id"] == self.trace_id, "Trace ID mismatch")
        agent, action = event["agent"], event["action"]
        if action == "delegate":
            self._delegate(agent, event["delegation"])
        else:
            require(action in ("create", "update", "link", "finish"), "Unknown event")
            self._node(agent, action, event["node"])
        self.finished = action == "finish"
        self.events.append(event)

    def append(self, file, agent, action, **data):
        event = dict(trace_id=self.trace_id or uuid.uuid4().hex,
                     seq=len(self.events) + 1, at=datetime.now(timezone.utc).isoformat(),
                     agent=agent, action=action, **data)
        self.apply(event)
        line = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
        file.write(line.encode("utf-8"))
        file.flush()
        os.fsync(file.fileno())


@contextmanager
def locked_graph(directory, *, create=False, write=False, at=None, trace_id=None, exclusive=False):
    """Lock the log itself through ID allocation, validation and durable append."""
    path = directory / "events.jsonl"
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(not any(directory.iterdir()), f"Directory {directory} is not empty")
    mode = "x+b" if create else "r+b" if write else "rb"
    with path.open(mode) as file:
        fcntl.flock(file, fcntl.LOCK_EX if create or write or exclusive else fcntl.LOCK_SH)
        graph = Graph()
        for number, line in enumerate(file, 1):
            try:
                require(line.endswith(b"\n"), "Incomplete log entry")
                graph.apply(json.loads(line))
            except (TypeError, KeyError, ValueError, AttributeError) as err:
                raise ValueError(f"events.jsonl line {number}: {err}") from err
            if at == number:
                break
        if not create:
            require(graph.nodes, "Empty trace")
            require(at is None or at == len(graph.events), "Event number outside the trace")
            require(not trace_id or trace_id == graph.trace_id, "TRACER_ID belongs to a different trace")
        yield graph, file
