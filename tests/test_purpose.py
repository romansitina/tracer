"""Exercise the independent purpose review on synthetic, isolated traces."""

import hashlib
import json
import unittest
from pathlib import Path

if __package__:
    from . import test_review as reviews
else:
    import test_review as reviews


def purpose_draft(snapshot):
    header = dict(reviews.research_header(snapshot), role="purpose")
    root = dict(nodes=["R1", "R1.F1"], verdict="partial", reason="Only the price is known.",
                recommendation="Check sales volume too.")
    finding = dict(nodes=["R1.F1"], verdict="fulfilled", reason="Price lists match.",
                   recommendation="")
    return dict(header, reviewer="Purpose reviewer", summary="Sales volume is missing.",
                purpose=[root, finding])


class PurposeReviewTest(unittest.TestCase):
    # Share the isolated CLI fixture without inheriting the other test cases.
    setUp = reviews.ReviewTest.setUp
    cli = reviews.ReviewTest.cli
    report_data = reviews.ReviewTest.report_data

    def closed_trace(self):
        trace = Path(self.cli("start"))
        self.cli(*reviews.START, "--task", "Explain the drop in revenue.",
                 "--purpose", "Decide on pricing.", "--methodology-purpose", "PRIVATE_PLAN")
        self.cli("add", "finding", "--parent", "R1", "--title", "Price lists",
                 "--task", "Compare price lists.", "--purpose", "Check the impact of discounts.",
                 "--result", "Price lists match.")
        self.cli("stop", "--result", "Prices stayed the same.")
        return trace, json.loads(self.cli("review"))

    def save(self, snapshot, purpose, *, plan=True, reject=False):
        trace = Path(snapshot["events_path"]).parent
        research = self.root / "research.json"
        research.write_text(json.dumps(reviews.draft(snapshot)), encoding="utf-8")
        args = ["--trace", trace, "review", "--save", research]
        if plan:
            method = self.root / "methodology.json"
            method.write_text(json.dumps(reviews.methodology_draft(snapshot)), encoding="utf-8")
            args.extend(["--methodology", method])
        if purpose is not None:
            args.extend(["--purpose", "-"])
        return self.cli(*args, data=json.dumps(purpose), reject=reject)

    def test_purpose_gets_a_private_copy_of_the_blind_projection(self):
        trace, snapshot = self.closed_trace()
        previous = dict(purpose_draft(snapshot), summary="PRIVATE_SUMMARY")
        self.save(snapshot, previous)
        packet = json.loads(self.cli("review", "--prepare"))
        part = packet["purpose"]
        task = Path(part["task_path"])
        folder = task.parent
        self.assertEqual(folder.parent, self.temp)
        self.assertEqual(part, dict(task_path=str(folder / "task.md"),
                                    events_path=str(folder / "events.jsonl"),
                                    draft_path=str(folder / "draft.json")))
        self.assertCountEqual([p.name for p in folder.iterdir()], ["task.md", "events.jsonl"])
        for role in ("research", "methodology"):
            self.assertNotEqual(folder, Path(packet[role]["task_path"]).parent)
        log = Path(part["events_path"])
        research = Path(packet["research"]["events_path"])
        self.assertFalse(log.samefile(research))
        raw = log.read_bytes()
        self.assertEqual(raw, research.read_bytes())
        text = task.read_text("utf-8")
        manifest = json.loads(text.partition("## Manifest")[2])
        self.assertEqual(manifest, dict(role="purpose", digest=hashlib.sha256(raw).hexdigest(),
                                        through_seq=len(raw.splitlines())))
        for secret in (trace.name, snapshot["trace_id"], snapshot["digest"], "PRIVATE_PLAN",
                       "PRIVATE_SUMMARY", *reviews.STEPS):
            self.assertNotIn(secret.encode(), text.encode() + raw)
        self.assertNotIn(b"R1.M1", raw)

    def test_verdicts_have_their_own_counts_and_leave_scores_and_history_intact(self):
        trace, snapshot = self.closed_trace()
        log = trace / "events.jsonl"
        original = log.read_bytes()
        draft = purpose_draft(snapshot)
        path = Path(self.save(snapshot, draft))
        before = path.read_bytes()
        first = json.loads(before)
        self.assertEqual(first["schema_version"], 3)
        self.assertEqual(first["purpose"], draft["purpose"])
        self.assertEqual(first["purpose_reviewer"], draft["reviewer"])
        self.assertEqual(first["purpose_summary"], draft["summary"])
        self.assertEqual(first["purpose_counts"], dict(fulfilled=1, partial=1, unfulfilled=0, unknown=0))
        self.assertEqual(first["coverage"]["purpose"], dict(assessed=2, total=2))
        self.assertEqual(first["scores"], dict(quality=33, efficiency=33, methodology=50))

        draft["purpose"][0].update(verdict="unfulfilled")
        draft["purpose"][1].update(verdict="unknown", recommendation="Provide the price lists.")
        second = json.loads(Path(self.save(snapshot, draft)).read_bytes())
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(second["purpose_counts"], dict(fulfilled=0, partial=0, unfulfilled=1, unknown=1))
        self.assertEqual(second["coverage"]["purpose"], dict(assessed=1, total=2))
        self.assertEqual(second["scores"], first["scores"])
        payload = self.report_data((trace / "report.html").read_text("utf-8"))
        self.assertCountEqual(payload["reviews"], [first, second])
        self.assertEqual(payload["events"], list(map(json.loads, original.splitlines())))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(log.read_bytes(), original)

    def test_invalid_drafts_leave_no_version_or_report_changes(self):
        trace, snapshot = self.closed_trace()
        report, log = trace / "report.html", trace / "events.jsonl"
        before = report.read_bytes(), log.read_bytes()
        draft = purpose_draft(snapshot)
        root, finding = draft["purpose"]
        self.save(snapshot, None, reject=True)
        self.save(snapshot, draft, plan=False, reject=True)
        self.cli("review", "--purpose", "-", data=json.dumps(draft), reject=True)
        for change in (
            dict(role="research"), dict(digest=snapshot["digest"]),
            dict(through_seq=snapshot["through_seq"]), dict(trace_id=snapshot["trace_id"]),
            dict(reviewer=" "), dict(summary=""), dict(purpose=[]),
            dict(purpose=[root]), dict(purpose=[finding]), dict(purpose=[root, root]),
            dict(purpose=[root, finding, dict(finding, nodes=["R1.M1"])]),
        ):
            with self.subTest(change=change):
                self.save(snapshot, dict(draft, **change), reject=True)
        for change in (
            dict(nodes=[]), dict(nodes=["R1", "R1.M1"]), dict(nodes=["R1", "R1.F99"]),
            dict(nodes=["R1", "R1"]), dict(verdict="strong"), dict(reason=" "),
            dict(recommendation=""), dict(verdict="unknown", recommendation=""),
            dict(verdict="unfulfilled", recommendation=" "), dict(percent=100),
        ):
            with self.subTest(row=change):
                changed = dict(draft, purpose=[dict(root, **change), finding])
                self.save(snapshot, changed, reject=True)
        self.assertFalse(list((trace / "reviews").glob("*.json")))
        self.assertEqual((report.read_bytes(), log.read_bytes()), before)

    def test_only_a_child_has_purpose_in_a_trace_without_a_plan(self):
        self.cli("start", "Revenue trends")
        check = self.cli("add", "verification", "--parent", "R1", "--title", "Price lists",
                         "--task", "Compare price lists.", "--purpose", "Check the impact of discounts.")
        self.cli("update", check, "--result", "Price lists match.")
        self.cli("add", "verification", "--parent", "R1", "--title", "Sales volume")
        self.cli("stop")
        snapshot = json.loads(self.cli("review"))
        packet = json.loads(self.cli("review", "--prepare"))
        self.assertIsNone(packet["methodology"])
        self.assertIn("purpose", packet)
        draft = purpose_draft(snapshot)
        missing = dict(verdict="unknown", reason="No purpose was recorded.", recommendation="Record a purpose.")
        draft["purpose"] = [dict(missing, nodes=["R1"]),
                            dict(draft["purpose"][1], nodes=["R1.V1"]),
                            dict(missing, nodes=["R1.V2"])]
        for index in (0, 2):
            for verdict in ("fulfilled", "partial", "unfulfilled"):
                with self.subTest(index=index, verdict=verdict):
                    rows = draft["purpose"].copy()
                    rows[index] = dict(rows[index], verdict=verdict)
                    self.save(snapshot, dict(draft, purpose=rows), plan=False, reject=True)
        saved = json.loads(Path(self.save(snapshot, draft, plan=False)).read_bytes())
        self.assertEqual(saved["coverage"]["purpose"], dict(assessed=1, total=3))
        self.assertEqual(saved["purpose_counts"]["unknown"], 2)
        self.assertIsNone(saved["scores"]["methodology"])

    def test_plan_purpose_alone_keeps_the_legacy_contract(self):
        self.cli(*reviews.START, "--methodology-purpose", "Check the effect of prices.")
        self.cli("stop")
        packet = json.loads(self.cli("review", "--prepare"))
        self.assertEqual(set(packet), {"trace_dir", "research", "methodology"})
        snapshot = json.loads(self.cli("review"))
        extra = purpose_draft(snapshot)
        extra["purpose"] = [dict(extra["purpose"][0], nodes=["R1"], verdict="unknown")]
        self.save(snapshot, extra, reject=True)
        saved = json.loads(Path(self.save(snapshot, None)).read_bytes())
        self.assertEqual(saved["schema_version"], 2)
        self.assertNotIn("purpose", saved)

    def test_root_purpose_added_after_start_is_enough_to_require_a_review(self):
        self.cli("start")
        self.cli("start", "Prices", "--task", "Compare price lists.", "--purpose", "Check the impact of discounts.")
        self.cli("stop", "--result", "Prices stayed the same.")
        snapshot = json.loads(self.cli("review"))
        packet = json.loads(self.cli("review", "--prepare"))
        self.save(snapshot, None, plan=False, reject=True)
        draft = purpose_draft(snapshot)
        draft["purpose"] = [dict(draft["purpose"][1], nodes=["R1"])]
        path = Path(packet["purpose"]["draft_path"])
        path.write_text(json.dumps(draft), encoding="utf-8")
        research = json.dumps(reviews.draft(snapshot))
        saved = self.cli("review", "--save", "-", "--purpose", path, data=research)
        self.assertEqual(json.loads(Path(saved).read_bytes())["purpose"], draft["purpose"])

    def test_list_and_report_revalidate_v3_and_keep_existing_v2(self):
        trace, snapshot = self.closed_trace()
        valid = Path(self.save(snapshot, purpose_draft(snapshot)))
        review = json.loads(valid.read_bytes())
        # Simulate a review saved before purpose assessments were introduced.
        old = json.loads(valid.read_bytes())
        old.update(id="a123456789ab", schema_version=2, rubric_version=2)
        for field in ("purpose", "purpose_counts", "purpose_summary", "purpose_reviewer"):
            del old[field]
        del old["coverage"]["purpose"]
        legacy = valid.with_name(old["id"] + ".json")
        original = json.dumps(old).encode()
        legacy.write_bytes(original)
        for index, field in enumerate(("purpose", "purpose_counts", "coverage")):
            broken = json.loads(valid.read_bytes())
            broken["id"] = f"{index:012x}"
            if field == "purpose":
                broken[field][0]["nodes"].append("R1.M1")
            elif field == "purpose_counts":
                broken[field]["partial"] += 1
            else:
                broken[field]["purpose"]["assessed"] -= 1
            valid.with_name(broken["id"] + ".json").write_text(json.dumps(broken), encoding="utf-8")
        listing = json.loads(self.cli("review", "--list"))
        self.assertCountEqual([r["id"] for r in listing], [valid.stem, legacy.stem])
        html = Path(self.cli("show", "--offline")).read_text("utf-8")
        self.assertCountEqual(self.report_data(html)["reviews"], [review, old])
        self.assertEqual(legacy.read_bytes(), original)
        self.assertEqual(len(list((trace / "reviews").glob("*.json"))), 5)


if __name__ == "__main__":
    unittest.main()
