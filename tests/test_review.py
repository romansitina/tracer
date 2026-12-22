"""Exercise post-research reviews without touching the workspace's own traces."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "skills" / "tracer" / "scripts" / "tracer"
CRITERIA = [
    "breadth", "depth", "alternatives", "falsification", "independence", "causality",
    "contradictions", "adaptation", "synthesis", "calibration",
    "timing", "duplication", "proportionality",
]
STEPS = ["Compare revenue.", "Check the impact of price changes."]
START = ("start", "Revenue trends", "--methodology", "\n".join(STEPS))


def research_header(snapshot):
    return dict(role="research", digest=snapshot["research_digest"],
                through_seq=snapshot["research_through_seq"])


def methodology_header(snapshot):
    return dict(role="methodology", **{k: snapshot[k] for k in ("trace_id", "through_seq", "digest")})


def draft(snapshot):
    review = research_header(snapshot)
    evidence = dict(nodes=["R1"], reason="There is no comparison with last year.",
                    recommendation="Add last year's data.")
    review.update(
        reviewer="Reviewer", summary="Seasonality remains possible.",
        criteria=[dict(evidence, criterion=code, rating="weak") for code in CRITERIA],
        agents=[dict(evidence, agent="A1", rating="weak")],
        annotations=[dict(evidence, kind="gap", title="Seasonality", criterion="breadth",
                          rating="weak", at=review["through_seq"])],
    )
    return review


def methodology_draft(snapshot):
    return dict(methodology_header(snapshot), reviewer="Methodology reviewer", summary="Partially complete.",
                methodology=[dict(commitment=step, percent=50, nodes=["R1"],
                                  reason="The comparison is incomplete.", recommendation="Add the missing data.")
                             for step in STEPS])


class ReviewTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("TRACER_")}
        # Keep the CLI's temporary copies inside this test's cleanup scope.
        self.temp = self.root / "tmp"
        self.temp.mkdir()
        self.env["TMPDIR"] = str(self.temp)

    def cli(self, *args, data="", reject=False):
        result = subprocess.run(
            [CLI, *args], cwd=self.root, env=self.env, text=True,
            input=data, capture_output=True, timeout=15,
        )
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode == 0, not reject, f"{args}: {result.stderr}")
        return result.stdout.strip()

    def save(self, review, *flags, methodology=None, reject=False):
        args = [*flags, "review", "--save", "-"]
        if methodology is not None:
            path = self.root / "methodology.json"
            path.write_text(json.dumps(methodology), encoding="utf-8")
            args.extend(["--methodology", path])
        return self.cli(*args, data=json.dumps(review), reject=reject)

    def report_data(self, html):
        data = re.search(r'<script[^>]+id="trace-data"[^>]*>(.*?)</script>', html, re.S)
        self.assertIsNotNone(data)
        return json.loads(data[1])

    def test_prepare_isolates_reviewers_from_each_other_and_prior_versions(self):
        trace = Path(self.cli(*START))
        self.cli("review", "--prepare", reject=True)
        self.assertEqual(list(self.temp.iterdir()), [])
        self.cli("stop")
        snapshot = json.loads(self.cli("review"))
        prior = draft(snapshot)
        method = methodology_draft(snapshot)
        version = Path(self.save(prior, methodology=method))
        (trace / "notes.txt").write_text("Private note", encoding="utf-8")

        packet = json.loads(self.cli("review", "--prepare"))
        self.assertEqual(packet["trace_dir"], str(trace))
        self.assertEqual(set(packet), {"trace_dir", "research", "methodology"})
        self.assertNotEqual(packet["research"]["task_path"], packet["methodology"]["task_path"])
        for role in ("research", "methodology"):
            part = packet[role]
            task = Path(part["task_path"])
            folder = task.parent
            self.assertEqual(folder.parent, self.temp)
            self.assertCountEqual([p.name for p in folder.iterdir()], ["task.md", "events.jsonl"])
            self.assertEqual(part, dict(task_path=str(folder / "task.md"),
                                        events_path=str(folder / "events.jsonl"),
                                        draft_path=str(folder / "draft.json")))
            copy = Path(part["events_path"])
            self.assertFalse(copy.samefile(trace / "events.jsonl"))
            text = task.read_text("utf-8")
            for secret in (self.root.name, trace.name, version.stem, prior["summary"],
                           method["summary"], "Private note"):
                self.assertNotIn(secret, text)
            manifest = json.loads(text.partition("## Manifest")[2])
            if role == "research":
                labels = {k: snapshot[k] for k in ("criteria", "ratings", "kinds")}
                self.assertEqual(manifest, dict(research_header(snapshot), **labels))
            else:
                self.assertEqual(manifest, methodology_header(snapshot))
                self.assertEqual(copy.read_bytes(), (trace / "events.jsonl").read_bytes())

    def test_research_packet_is_identical_across_different_and_missing_plans(self):
        packets = []
        for plan in ("SENTINEL_ALPHA", "SENTINEL_BETA", None):
            args = ["--methodology", plan] if plan else []
            self.cli("start", "Revenue trends", *args)
            q = self.cli("add", "question", "--parent", "R1", "--title", "Why?")
            agent = json.loads(self.cli("delegate", "--scope", q, "--context", "R1"))["agent_id"]
            self.cli("--agent", agent, "delegate", "--scope", q)
            self.cli("stop")
            snapshot = json.loads(self.cli("review"))
            packet = json.loads(self.cli("review", "--prepare"))
            if plan:
                self.assertIn(plan, Path(packet["methodology"]["events_path"]).read_text("utf-8"))
            else:
                self.assertIsNone(packet["methodology"])
            task = Path(packet["research"]["task_path"]).read_bytes()
            log = Path(packet["research"]["events_path"]).read_bytes()
            packets.append((task, log))
            for secret in ("SENTINEL_", "R1.M1", snapshot["digest"], snapshot["trace_id"]):
                self.assertNotIn(secret.encode(), task + log)
            self.assertEqual(hashlib.sha256(log).hexdigest(), snapshot["research_digest"])
            events = list(map(json.loads, log.splitlines()))
            self.assertEqual([e["seq"] for e in events], [1, 2, 3, 4, 5])
            self.assertEqual(snapshot["research_through_seq"], 5)
            self.assertEqual(events[2]["delegation"]["context"], ["R1"])
            self.assertEqual(events[3]["delegation"]["context"], [])
            for event in events:
                self.assertNotIn("trace_id", event)
                self.assertNotIn("at", event)
        self.assertEqual(packets[0], packets[1])
        self.assertEqual(packets[0], packets[2])

    def test_only_the_methodology_score_changes_when_compliance_changes(self):
        # A late title update puts the plan at step 3, not step 2.
        self.cli("start")
        self.cli(*START)
        self.cli("stop")
        snapshot = json.loads(self.cli("review"))
        review = draft(snapshot)
        note = review["annotations"][0]
        review["annotations"] = [dict(note, at=i) for i in (1, 2, 3)]
        method = methodology_draft(snapshot)
        for percent in (0, 100):
            for item in method["methodology"]:
                item.update(percent=percent, nodes=["R1.M1"])
            saved = json.loads(Path(self.save(review, methodology=method)).read_bytes())
            self.assertEqual(saved["scores"], dict(quality=33, efficiency=33, methodology=percent))
            self.assertEqual([a["at"] for a in saved["annotations"]], [1, 2, 4])
        self.assertEqual(len(json.loads(self.cli("review", "--list"))), 2)

    def test_layers_follow_late_inputs_at_each_step_and_ignore_cycles(self):
        self.cli("start", "Revenue trends")
        finding = self.cli("add", "finding", "--parent", "R1", "--title", "Decline")
        check = self.cli("add", "verification", "--parent", "R1", "--title", "Check prices")
        self.cli("link", finding, "derives_from", check)
        synthesis = self.cli("add", "synthesis", "--parent", "R1", "--title", "Summary",
                             "--rel", "synthesizes", finding)
        # V → F → S is established. The later S → V must not change its layers.
        self.cli("link", check, "derives_from", synthesis)
        self.cli("stop")
        review = draft(json.loads(self.cli("review")))
        note = review["annotations"][0]
        expected = [(3, finding, 1), (4, finding, 2), (5, synthesis, 3),
                    (6, check, 1), (6, finding, 2), (6, synthesis, 3)]
        review["annotations"] = [dict(note, at=at, nodes=[node]) for at, node, _ in expected]
        saved = json.loads(Path(self.save(review)).read_bytes())
        self.assertEqual([(n["at"], n["nodes"][0], n["layer"]) for n in saved["annotations"]],
                         expected)
        self.assertIn(dict(type="derives_from", target=synthesis),
                      json.loads(self.cli("show", check))["relations"])

    def test_list_and_report_skip_broken_tampered_and_foreign_versions(self):
        self.cli("start", "Revenue")
        self.cli("stop")
        foreign = Path(self.save(draft(json.loads(self.cli("review")))))
        self.cli("start", "Revenue")
        self.cli("stop")
        review = draft(json.loads(self.cli("review")))
        valid = Path(self.save(review))
        broken = Path(self.save(review))
        tampered = Path(self.save(review))
        stale = Path(self.save(review))
        broken.write_text("{", encoding="utf-8")
        changed = json.loads(tampered.read_bytes())
        changed["scores"]["quality"] = 100
        tampered.write_text(json.dumps(changed), encoding="utf-8")
        changed = json.loads(stale.read_bytes())
        changed["research_digest"] = "0" * 64
        stale.write_text(json.dumps(changed), encoding="utf-8")
        (valid.parent / foreign.name).write_bytes(foreign.read_bytes())

        listed = json.loads(self.cli("review", "--list"))
        self.assertEqual([entry["id"] for entry in listed], [valid.stem])
        html = Path(self.cli("show", "--offline")).read_text("utf-8")
        self.assertEqual(self.report_data(html)["reviews"], [json.loads(valid.read_bytes())])
        self.assertEqual(len(list(valid.parent.glob("*.json"))), 5)

    def test_snapshot_and_agent_permissions(self):
        self.cli("review", reject=True)
        trace = Path(self.cli("start", "Revenue trends"))
        agent = json.loads(self.cli("delegate", "--scope", "R1"))["agent_id"]
        finding = self.cli("--agent", agent, "add", "finding", "--parent", "R1",
                           "--title", "Revenue fell")
        for args in ((), ("--list",), ("--save", "-")):
            self.cli("review", *args, data="{}", reject=True)
        self.cli("stop")
        log = trace / "events.jsonl"
        events = list(map(json.loads, log.read_bytes().splitlines()))
        snapshot = json.loads(self.cli("review"))
        self.assertEqual(snapshot["trace_id"], events[0]["trace_id"])
        self.assertEqual(snapshot["through_seq"], events[-1]["seq"])
        self.assertEqual(snapshot["events_path"], str(log))
        self.assertTrue(snapshot["digest"])
        self.assertEqual(list(snapshot["criteria"]), CRITERIA)
        self.assertCountEqual(snapshot["ratings"],
                              ["strong", "adequate", "weak", "critical", "unknown"])
        self.assertCountEqual(snapshot["kinds"],
                              ["gap", "observation", "early_close", "overwork", "reopen"])
        self.assertEqual(snapshot["criteria"]["breadth"], "Breadth of research")
        self.assertEqual(snapshot["ratings"]["strong"], "Strong")
        self.assertEqual(snapshot["kinds"]["early_close"], "Premature closure")

        review = draft(snapshot)
        primary = review["agents"][0]
        delegate = dict(primary, agent=agent, nodes=[finding])
        for agents in ([primary], [primary, delegate, primary],
                       [primary, dict(primary, agent="A99")]):
            self.save(dict(review, agents=agents), reject=True)
        review["agents"].append(delegate)
        self.cli("--agent", agent, "review", reject=True)
        self.cli("--agent", agent, "review", "--list", reject=True)
        self.save(review, "--agent", agent, reject=True)
        self.assertEqual(json.loads(self.cli("review", "--list")), [])
        self.save(review)

    def test_reviews_are_versioned_and_embedded_without_changing_replay(self):
        trace = Path(self.cli(*START))
        question = self.cli("add", "question", "--parent", "R1", "--title", "What changed?")
        self.cli("stop")
        log = trace / "events.jsonl"
        original = log.read_bytes()
        graph = self.cli("show", "--json")
        replay = self.cli("show", "--at", "2")
        snapshot = json.loads(self.cli("review"))
        review = draft(snapshot)
        method = methodology_draft(snapshot)
        review["summary"] = "Add the missing data </script><script>alert('review-test')</script>"
        method["methodology"][0]["percent"] = 100
        review["annotations"].append(dict(review["annotations"][0], kind="observation",
                                          at=2, nodes=[question], title="Choice of question"))
        for item in review["criteria"]:
            item["rating"] = "strong" if item["criterion"] in CRITERIA[:10] else "weak"
        review["criteria"][1]["rating"] = "unknown"
        source = self.root / "review.json"
        source.write_text(json.dumps(review, ensure_ascii=False), encoding="utf-8")
        path = Path(self.cli("review", "--save", source, "--methodology", "-",
                             data=json.dumps(method)))
        before = path.read_bytes()
        first = json.loads(before)
        self.assertEqual(path, trace / "reviews" / f"{first['id']}.json")
        self.assertTrue(first["created_at"])
        self.assertEqual((first["schema_version"], first["rubric_version"]), (2, 2))
        for key in ("trace_id", "through_seq", "digest", "research_digest"):
            self.assertEqual(first[key], snapshot[key])
        for key in ("summary", "reviewer", "criteria", "agents"):
            self.assertEqual(first[key], review[key])
        self.assertEqual(first["methodology"], method["methodology"])
        self.assertEqual(first["methodology_summary"], method["summary"])
        self.assertEqual(first["methodology_reviewer"], method["reviewer"])
        self.assertEqual(first["scores"], dict(quality=100, methodology=75, efficiency=33))
        self.assertEqual([a["id"] for a in first["annotations"]], ["G1", "N1"])
        self.assertEqual([(a["at"], a["layer"]) for a in first["annotations"]], [(4, 0), (3, 1)])

        review["summary"] = "Second independent review"
        method["methodology"][1]["percent"] = None
        for item in review["criteria"]:
            item["rating"] = "critical" if item["criterion"] in CRITERIA[:10] else "adequate"
        second = json.loads(Path(self.save(review, methodology=method)).read_bytes())
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(second["scores"], dict(quality=0, methodology=100, efficiency=67))
        self.assertEqual(path.read_bytes(), before)
        listing = json.loads(self.cli("review", "--list"))
        self.assertEqual([entry["id"] for entry in listing], [second["id"], first["id"]])
        report = trace / "report.html"
        for refresh in (False, True):
            if refresh:
                self.cli("show", "--offline")
            html = report.read_text("utf-8")
            self.assertNotIn(first["summary"], html)
            payload = self.report_data(html)
            self.assertCountEqual(payload["reviews"], [first, second])
            self.assertEqual(payload["events"], list(map(json.loads, original.splitlines())))
        self.assertEqual(json.loads(self.cli("review"))["digest"], snapshot["digest"])
        self.assertEqual(self.cli("show", "--json"), graph)
        self.assertEqual(self.cli("show", "--at", "2"), replay)
        self.assertEqual(log.read_bytes(), original)
        self.cli("validate")

    def test_v1_is_readable_but_its_joint_draft_cannot_be_submitted(self):
        trace = Path(self.cli(*START))
        self.cli("stop")
        snapshot = json.loads(self.cli("review"))
        joint = draft(snapshot)
        del joint["role"]
        joint.update({k: snapshot[k] for k in ("trace_id", "through_seq", "digest")})
        joint["annotations"][0]["at"] = snapshot["through_seq"]
        joint["methodology"] = methodology_draft(snapshot)["methodology"]
        self.save(joint, reject=True)

        legacy = dict(joint, schema_version=1, rubric_version=1, id="123456789abc",
                      created_at="2025-01-01T00:00:00+00:00",
                      annotations=[dict(joint["annotations"][0], id="G1", layer=0)],
                      scores=dict(quality=33, methodology=50, efficiency=33),
                      coverage={key: dict(assessed=n, total=n) for key, n in
                                (("quality", 10), ("methodology", 2), ("efficiency", 3))})
        path = trace / "reviews" / "123456789abc.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(legacy), encoding="utf-8")
        before = path.read_bytes()
        listing = json.loads(self.cli("review", "--list"))
        self.assertEqual([entry["id"] for entry in listing], [legacy["id"]])
        html = Path(self.cli("show", "--offline")).read_text("utf-8")
        self.assertEqual(self.report_data(html)["reviews"], [legacy])
        self.assertEqual(path.read_bytes(), before)

    def test_legacy_trace_without_methodology_can_be_selected_explicitly(self):
        trace = Path(self.cli("init", "Archive", "--dir", self.root / "archive"))
        flags = ("--trace", trace)
        self.cli(*flags, "finish")
        current = Path(self.cli("start", "New research"))
        snapshot = json.loads(self.cli(*flags, "review"))
        review = draft(snapshot)
        self.save(review, *flags, methodology=methodology_draft(snapshot), reject=True)
        self.save(review, *flags, methodology=dict(methodology_draft(snapshot), methodology=[]),
                  reject=True)
        for item in review["criteria"]:
            item["rating"] = "unknown"
        review["annotations"][0].update(kind="observation", rating="unknown")
        path = Path(self.save(review, *flags))
        self.assertEqual(path.parent, trace / "reviews")
        saved = json.loads(path.read_bytes())
        self.assertEqual(saved["methodology"], [])
        self.assertEqual(saved["scores"], dict(quality=None, methodology=None, efficiency=None))
        self.assertEqual(json.loads(self.cli(*flags, "review", "--list"))[0]["id"], saved["id"])
        self.assertFalse((current / "reviews").exists())
        self.assertFalse(json.loads(self.cli("show", "--json"))["finished"])

    def test_invalid_reviews_leave_no_versions_or_report_changes(self):
        trace = Path(self.cli(*START))
        question = self.cli("add", "question", "--parent", "R1", "--title", "Why?")
        report = Path(self.cli("stop"))
        original = report.read_bytes()
        snapshot = json.loads(self.cli("review"))
        review = draft(snapshot)
        method = methodology_draft(snapshot)
        self.save(review, reject=True)
        self.save(method, methodology=review, reject=True)
        self.cli("review", "--save", "-", "--methodology", "-", data=json.dumps(review), reject=True)
        self.cli("review", "--methodology", "-", data=json.dumps(method), reject=True)
        criteria = review["criteria"]
        for change in (
            dict(role="methodology"), dict(trace_id=snapshot["trace_id"]),
            dict(through_seq=snapshot["through_seq"]), dict(digest=snapshot["digest"]),
            dict(criteria=criteria[:-1]), dict(criteria=criteria + [criteria[0]]),
            dict(methodology=[]), dict(annotations=[]),
        ):
            with self.subTest(role="research", field=next(iter(change))):
                self.save(dict(review, **change), methodology=method, reject=True)
        for change in (
            dict(role="research"), dict(trace_id="other"), dict(through_seq=3),
            dict(digest=snapshot["research_digest"]), dict(criteria=criteria),
            dict(methodology=[]), dict(reviewer=" "), dict(summary=""),
        ):
            with self.subTest(role="methodology", field=next(iter(change))):
                self.save(review, methodology=dict(method, **change), reject=True)
        for field, errors in (
            ("criteria", [dict(criterion="other"), dict(rating="bad"), dict(reason=" ")]),
            ("methodology", [dict(commitment="Measure the margin."), dict(percent=33),
                             dict(percent=False)]),
            ("agents", [dict(rating="bad")]),
            ("annotations", [dict(at=0), dict(at=True), dict(at=4), dict(at=1, nodes=[question]),
                             dict(kind="other"), dict(criterion="other"), dict(rating="bad")]),
        ):
            part = method if field == "methodology" else review
            errors.append(dict(nodes=["R1.Q99"]))
            if field != "methodology":
                errors.append(dict(nodes=["R1.M1"]))
            for change in errors:
                with self.subTest(section=field, change=change):
                    rows = part[field].copy()
                    rows[0] = dict(rows[0], **change)
                    changed = dict(part, **{field: rows})
                    if field == "methodology":
                        self.save(review, methodology=changed, reject=True)
                    else:
                        self.save(changed, methodology=method, reject=True)
        self.cli("review", "--save", "-", data="{", reject=True)
        self.assertEqual(json.loads(self.cli("review", "--list")), [])
        self.assertFalse(list((trace / "reviews").glob("*.json")))
        self.assertEqual(report.read_bytes(), original)

    def test_review_is_bound_to_the_actual_events(self):
        trace = Path(self.cli("start", "Revenue"))
        self.cli("stop")
        snapshot = json.loads(self.cli("review"))
        log = trace / "events.jsonl"
        log.write_text(log.read_text("utf-8").replace("Revenue", "Prices"), encoding="utf-8")
        modified = json.loads(self.cli("review"))
        self.assertEqual(modified["trace_id"], snapshot["trace_id"])
        self.assertEqual(modified["through_seq"], snapshot["through_seq"])
        self.assertNotEqual(modified["digest"], snapshot["digest"])
        self.assertNotEqual(modified["research_digest"], snapshot["research_digest"])
        self.save(draft(snapshot), reject=True)
        self.assertEqual(json.loads(self.cli("review", "--list")), [])


if __name__ == "__main__":
    unittest.main()
