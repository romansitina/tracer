"""Versioned assessments, separate from the immutable research history."""
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from graph import STEP_TEXT, nonempty, require

QUALITY = {
    "breadth": "Breadth of research", "depth": "Depth of verification",
    "alternatives": "Alternative explanations", "falsification": "Attempts to disprove claims",
    "independence": "Independent verification", "causality": "Support for causal claims",
    "contradictions": "Resolving contradictions", "adaptation": "Response to findings",
    "synthesis": "Synthesis of findings", "calibration": "How well conclusions fit the evidence",
}
EFFICIENCY = {
    "timing": "Timing of conclusions", "duplication": "Value of repeated work",
    "proportionality": "Allocation of effort",
}
CRITERIA = {**QUALITY, **EFFICIENCY}
POINTS = {"strong": 3, "adequate": 2, "weak": 1, "critical": 0, "unknown": None}
LABELS = dict(
    criteria=CRITERIA,
    ratings=dict(strong="Strong", adequate="Adequate", weak="Weak", critical="Critical",
                 unknown="Unknown"),
    kinds=dict(gap="Gap", observation="Observation", early_close="Premature closure",
               overwork="Excess work", reopen="Reopening"),
)


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def snapshot(events):
    return dict(trace_id=events[0]["trace_id"], through_seq=events[-1]["seq"],
                digest=hashlib.sha256(canonical(events)).hexdigest())


def research_input(events):
    """Project the work without the plan, run identity or wall-clock metadata.

    The private index maps each visible sequence number back to replay time.
    Graph validation forbids any edges to the plan except delegation context.
    """
    visible, index = [], []
    for event in events:
        item = dict(seq=len(visible)+1, action=event["action"], agent=event["agent"])
        if event["action"] == "delegate":
            task = event["delegation"]
            item["delegation"] = dict(id=task["id"], parent=task["parent"], scope=task["scope"],
                                      context=[k for k in task["context"] if k != "R1.M1"])
        else:
            node = event["node"]
            if node["type"] == "methodology":
                continue
            item["node"] = {k: node[k] for k in (
                "id", "type", "parent", "author", "status", "outcome", "title", "detail",
                *STEP_TEXT, "short_title", "relations", "evidence") if k in node}
        index.append(event["seq"])
        visible.append(item)
    raw = b"".join(canonical(event) + b"\n" for event in visible)
    header = dict(role="research", digest=hashlib.sha256(raw).hexdigest(), through_seq=len(visible))
    return raw, header, index


def manifest(events):
    _, header, _ = research_input(events)
    return dict(**snapshot(events), **LABELS, research_digest=header["digest"],
                research_through_seq=header["through_seq"])


def packet(instruction_file, manifest, raw):
    instructions = Path(__file__).resolve().parents[1] / "references" / instruction_file
    text = instructions.read_text("utf-8") + "\n" + json.dumps(manifest, ensure_ascii=False, indent=2)
    folder = Path(tempfile.mkdtemp(prefix="tracer-review-"))
    task = folder / "task.md"
    log = folder / "events.jsonl"
    try:
        log.write_bytes(raw)
        task.write_text(text + "\n", encoding="utf-8")
    except OSError:
        log.unlink(missing_ok=True)
        task.unlink(missing_ok=True)
        folder.rmdir()
        raise
    return dict(task_path=str(task), events_path=str(log), draft_path=str(folder / "draft.json"))


def purpose_nodes(events):
    """Last state of each research step. The plan has its own reviewer."""
    return {e["node"]["id"]: e["node"] for e in events
            if "node" in e and e["node"]["type"] != "methodology"}


def has_purpose(events):
    return any("purpose" in node for node in purpose_nodes(events).values())


def prepare(directory, events, file):
    raw, header, index = research_input(events)
    packets = dict(research=packet("reviewer.md", dict(**header, **LABELS), raw), methodology=None)
    try:
        if len(index) != len(events):
            file.seek(0)
            packets["methodology"] = packet("methodology-reviewer.md",
                                            dict(role="methodology", **snapshot(events)), file.read())
        if has_purpose(events):
            packets["purpose"] = packet("purpose-reviewer.md", dict(header, role="purpose"), raw)
    except OSError:
        for item in packets.values():
            if item:
                Path(item["task_path"]).unlink()
                Path(item["events_path"]).unlink()
                Path(item["task_path"]).parent.rmdir()
        raise
    return dict(trace_dir=str(directory), **packets)


# As on the map, use the longest path through direct inputs, falling back
# to the dotted parent. Supporting/contradicting a claim is not an input.
INPUTS = {"derives_from", "synthesizes", "tests", "reviews", "supersedes", "plans"}
BRANCH = {"proposes", "decomposes"}


def layers_at(events, at):
    nodes = {e["node"]["id"]: e["node"] for e in events[:at] if "node" in e}
    order = {key: i for i, key in enumerate(nodes)}
    inputs = {key: set() for key in nodes}
    late = []
    for key, node in nodes.items():
        for rel in node["relations"]:
            kind, target = rel["type"], rel["target"]
            if kind in BRANCH:
                first, second = sorted((key, target), key=order.get)
                inputs[second].add(first)
            elif kind in INPUTS and node["parent"]:
                if order[target] < order[key]:
                    inputs[key].add(target)
                else:
                    late.append((key, target))

    def depends_on(source, key):
        todo, seen = [source], set()
        while todo:
            ref = todo.pop()
            if ref == key:
                return True
            if ref and ref not in seen:
                seen.add(ref)
                todo.extend(inputs[ref])
                todo.append(nodes[ref]["parent"])
        return False

    for key, target in late:
        if not depends_on(target, key):
            inputs[key].add(target)
    # Resolve acyclic dependencies iteratively, including later links.
    layers = {}
    for key in nodes:
        stack = [key]
        while stack:
            ref = stack[-1]
            parent = nodes[ref]["parent"]
            deps = inputs[ref] or ({parent} if parent else set())
            missing = [d for d in deps if d not in layers]
            if missing:
                stack.extend(missing)
            else:
                layers[ref] = 1 + max((layers[d] for d in deps), default=-1)
                stack.pop()
    return layers


COMMON = {"nodes", "reason", "recommendation"}
SECTIONS = {
    "criteria": {"criterion", "rating"},
    "methodology": {"commitment", "percent"},
    "agents": {"agent", "rating"},
    "annotations": {"kind", "criterion", "rating", "at", "title"},
}
DRAFT_KEYS = set(SECTIONS) | {"trace_id", "through_seq", "digest", "reviewer", "summary"}
METADATA = {"schema_version", "rubric_version", "id", "created_at", "scores", "coverage"}
SEPARATION = {"research_digest", "methodology_reviewer", "methodology_summary"}
RESEARCH_FIELDS = {"role", "through_seq", "digest", "reviewer", "summary",
                   "criteria", "agents", "annotations"}
METHOD_FIELDS = {"role", "trace_id", "through_seq", "digest", "reviewer", "summary", "methodology"}
PURPOSE_FIELDS = {"role", "through_seq", "digest", "reviewer", "summary", "purpose"}
PURPOSE_VERDICTS = ("fulfilled", "partial", "unfulfilled", "unknown")


def draft_keys(version):
    keys = DRAFT_KEYS.copy()
    if version >= 2:
        keys.update(SEPARATION)
    if version >= 3:
        keys.update(("purpose", "purpose_reviewer", "purpose_summary"))
    return keys


def check_fields(obj, fields, label):
    require(isinstance(obj, dict), f"{label} must be a JSON object")
    diff = set(obj) ^ fields
    require(not diff, f"Missing or unexpected fields in {label}: {', '.join(sorted(diff))}")


def combine(events, research, method, purpose=None):
    """Bind the independent drafts to the complete run after checking each input."""
    _, header, index = research_input(events)
    check_fields(research, RESEARCH_FIELDS, "Research review")
    require(type(research["through_seq"]) is int and
            all(research[k] == value for k, value in header.items()),
            "The research review does not match the supplied events or role")
    original = snapshot(events)
    has_plan = len(index) != len(events)
    require(has_plan == (method is not None),
            "Include --methodology JSON if the trace contains a plan. Otherwise omit it.")
    if has_plan:
        check_fields(method, METHOD_FIELDS, "Methodology review")
        require(method["role"] == "methodology" and type(method["through_seq"]) is int
                and all(method[k] == value for k, value in original.items()),
                "The methodology review does not match the trace or role")
    require(has_purpose(events) == (purpose is not None),
            "Include --purpose JSON if any research step has a purpose. Otherwise omit it.")
    if purpose is not None:
        check_fields(purpose, PURPOSE_FIELDS, "Purpose review")
        require(type(purpose["through_seq"]) is int and
                all(purpose[k] == value for k, value in dict(header, role="purpose").items()),
                "The purpose review does not match the supplied events or role")
    require(isinstance(research["annotations"], list), "Expected an annotations array")
    notes = []
    for i, note in enumerate(research["annotations"]):
        check_fields(note, COMMON | SECTIONS["annotations"], f"annotations[{i}]")
        at = note["at"]
        require(type(at) is int and 1 <= at <= len(index), f"annotations[{i}].at is outside the supplied event range")
        notes.append(dict(note, at=index[at-1]))
    draft = dict(**original, reviewer=research["reviewer"], summary=research["summary"],
                 agents=research["agents"], criteria=research["criteria"], annotations=notes,
                 research_digest=header["digest"], methodology=method["methodology"] if has_plan else [],
                 methodology_reviewer=method["reviewer"] if has_plan else None,
                 methodology_summary=method["summary"] if has_plan else None)
    if purpose is not None:
        draft.update(purpose=purpose["purpose"], purpose_reviewer=purpose["reviewer"],
                     purpose_summary=purpose["summary"])
    return draft


def validate_purpose(draft, events):
    nodes = purpose_nodes(events)
    require(any("purpose" in node for node in nodes.values()), "No step purposes were recorded")
    require(nonempty(draft["purpose_reviewer"]) and nonempty(draft["purpose_summary"]),
            "Provide the purpose reviewer's name and summary")
    require(isinstance(draft["purpose"], list), "Expected a purpose array")
    remaining = set(nodes)
    for i, row in enumerate(draft["purpose"]):
        label = f"purpose[{i}]"
        check_fields(row, COMMON | {"verdict"}, label)
        refs = row["nodes"]
        require(isinstance(refs, list) and refs and all(nonempty(k) and k in nodes for k in refs)
                and len(set(refs)) == len(refs), f"{label} requires unique node IDs excluding the methodology")
        key = refs[0]
        require(key in remaining, f"{label} reviews the purpose of {key} more than once")
        remaining.remove(key)
        verdict = row["verdict"]
        require(verdict in PURPOSE_VERDICTS, f"{label} has an invalid verdict")
        require("purpose" in nodes[key] or verdict == "unknown",
                f"{label} must use unknown because {key} has no recorded purpose")
        require(nonempty(row["reason"]), f"{label} requires a reason")
        advice = row["recommendation"]
        require(nonempty(advice) or (verdict == "fulfilled" and advice == ""),
                f"{label} requires a recommendation")
    require(not remaining, f"Missing purpose reviews for nodes {', '.join(sorted(remaining))}")


def validate(draft, events, version):
    check_fields(draft, draft_keys(version), "Review")
    require(type(draft["through_seq"]) is int and
            all(draft[k] == value for k, value in snapshot(events).items()),
            "The trace has changed or the review belongs to a different trace")
    require(nonempty(draft["reviewer"]) and nonempty(draft["summary"]),
            "Provide the reviewer's name and summary")
    created = {e["node"]["id"]: e["seq"] for e in events if e["action"] == "create"}
    plan = events[created["R1.M1"]-1]["node"]["detail"] if "R1.M1" in created else ""
    if version >= 3:
        validate_purpose(draft, events)
    if version >= 2:
        _, header, _ = research_input(events)
        require(draft["research_digest"] == header["digest"], "Research review input mismatch")
        for field in ("methodology_reviewer", "methodology_summary"):
            require(nonempty(draft[field]) if plan else draft[field] is None,
                    f"Invalid {field} in the methodology review")
    agents = {"A1"} | {e["delegation"]["id"] for e in events if e["action"] == "delegate"}
    for section, fields in SECTIONS.items():
        rows = draft[section]
        require(isinstance(rows, list) and (rows or section == "methodology"),
                f"Missing review entries in {section}")
        for i, item in enumerate(rows):
            label = f"{section}[{i}]"
            check_fields(item, fields | COMMON, label)
            for key in fields - {"at", "percent"} | {"reason", "recommendation"}:
                require(nonempty(item[key]), f"{label}.{key} must contain text")
            if "criterion" in fields:
                require(item["criterion"] in CRITERIA, f"{label} has an invalid criterion")
            if "rating" in fields:
                require(item["rating"] in POINTS, f"{label} has an invalid rating")
            if section == "methodology":
                pct = item["percent"]
                require(pct is None or type(pct) is int and pct in (0, 25, 50, 75, 100),
                        f"{label}.percent must be 0, 25, 50, 75, 100 or null")
                require(item["commitment"] in plan, f"{label} must quote R1.M1 verbatim")
            at = item.get("at", len(events))
            if section == "annotations":
                require(type(at) is int and 1 <= at <= len(events), f"{label} has an invalid event number")
                require(item["kind"] in LABELS["kinds"], f"{label} has an invalid annotation kind")
            refs = item["nodes"]
            require(isinstance(refs, list) and refs and
                    all(nonempty(ref) and ref in created and created[ref] <= at for ref in refs)
                    and len(set(refs)) == len(refs),
                    f"{label} must reference unique node IDs that exist at event {at}")
            if version >= 2 and section != "methodology":
                require("R1.M1" not in refs and at != created.get("R1.M1"),
                        f"{label} references the methodology, which the research reviewer did not receive")

    def check_coverage(section, key, expected):
        refs = [row[key] for row in draft[section]]
        require(len(refs) == len(expected) and set(refs) == set(expected),
                f"{section} must include each item exactly once: {', '.join(sorted(expected))}")

    check_coverage("criteria", "criterion", CRITERIA)
    check_coverage("agents", "agent", agents)
    steps = [row["commitment"].strip() for row in draft["methodology"]]
    require(bool(steps) == bool(plan) and len(steps) == len(set(steps)),
            "List each commitment in R1.M1 once. Use an empty array if there is no plan.")


def build(draft, events, key, stamp, version):
    validate(draft, events, version)
    scores, coverage = {}, {}
    points = {row["criterion"]: POINTS[row["rating"]] for row in draft["criteria"]}
    for name, values, maximum in (
        ("quality", [points[c] for c in QUALITY], 3),
        ("methodology", [row["percent"] for row in draft["methodology"]], 100),
        ("efficiency", [points[c] for c in EFFICIENCY], 3),
    ):
        known = [v for v in values if v is not None]
        coverage[name] = dict(assessed=len(known), total=len(values))
        scores[name] = round(100 * sum(known) / (maximum * len(known))) if known else None
    notes, counts = [], {"G": 0, "N": 0}
    last_at = None
    for note in draft["annotations"]:
        prefix = "G" if note["kind"] == "gap" else "N"
        counts[prefix] += 1
        if note["at"] != last_at:
            last_at = note["at"]
            layers = layers_at(events, last_at)
        notes.append(dict(note, id=prefix + str(counts[prefix]), layer=layers[note["nodes"][0]]))
    review = dict(draft, annotations=notes, schema_version=version, rubric_version=version, id=key,
                  created_at=stamp, scores=scores, coverage=coverage)
    if version >= 3:
        totals = dict.fromkeys(PURPOSE_VERDICTS, 0)
        for row in draft["purpose"]:
            totals[row["verdict"]] += 1
        review["purpose_counts"] = totals
        total = len(draft["purpose"])
        coverage["purpose"] = dict(assessed=total - totals["unknown"], total=total)
    return review


def read_version(path, events):
    # Revalidate sidecars before inclusion in either an offline or a shared map.
    data = json.loads(path.read_text("utf-8"))
    version = data.get("schema_version") if isinstance(data, dict) else None
    require(type(version) is int and version in (1, 2, 3), "Unknown review version")
    keys = draft_keys(version)
    metadata = METADATA | {"purpose_counts"} if version == 3 else METADATA
    check_fields(data, keys | metadata, "Saved review")
    stamp = data["created_at"]
    require(nonempty(stamp) and datetime.fromisoformat(stamp).tzinfo is not None, "Missing timestamp or time zone")
    draft = {k: data[k] for k in sorted(keys)}
    require(isinstance(draft["annotations"], list), "Missing annotations")
    notes = []
    for note in draft["annotations"]:
        check_fields(note, SECTIONS["annotations"] | COMMON | {"id", "layer"}, "Annotation")
        notes.append({k: v for k, v in note.items() if k not in ("id", "layer")})
    draft["annotations"] = notes
    review = build(draft, events, path.stem, stamp, version)
    require(canonical(review) == canonical(data), "Invalid version or calculated values")
    return review


def versions(directory, events):
    folder = directory / "reviews"
    if events[-1]["action"] != "finish" or folder.is_symlink() or not folder.is_dir():
        return []
    found = []
    for path in folder.glob("*.json"):
        if not re.fullmatch(r"[0-9a-f]{12}", path.stem) or path.is_symlink() or not path.is_file():
            continue
        try:
            found.append(read_version(path, events))
        except (ValueError, OSError, RecursionError, OverflowError) as err:
            print(f"tracer: Skipping review {path.name} ({err})", file=sys.stderr)
    return sorted(found, key=lambda r: r["created_at"], reverse=True)


def list_versions(directory, events):
    return [{k: review[k] for k in ("id", "created_at", "schema_version", "reviewer", "scores",
                                    "coverage", "summary", "methodology_summary",
                                    "purpose_counts", "purpose_summary") if k in review}
            for review in versions(directory, events)]


def save(directory, events, research, method, purpose=None):
    from report import render
    key = uuid.uuid4().hex[:12]
    draft = combine(events, research, method, purpose)
    review = build(draft, events, key, datetime.now(timezone.utc).isoformat(),
                   version=3 if purpose is not None else 2)
    content = (json.dumps(review, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    folder = directory / "reviews"
    require(not folder.is_symlink(), "The reviews directory cannot be a symlink")
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / (key + ".json")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
        try:
            temp.write(content)
            temp.close()
            os.link(temp.name, target)  # Atomic publication without replacing a version.
        finally:
            Path(temp.name).unlink(missing_ok=True)
    try:
        render(directory, events)
    except Exception:
        target.unlink()
        raise
    return target
