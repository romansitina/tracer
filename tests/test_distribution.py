"""Verify the downloadable package and the exact records embedded in Pages."""

import json
import sys
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "tracer" / "scripts"))

from graph import locked_graph
from package_skill import ARCHIVE, FILES, SKILL
from report import page
from reviews import versions


class DistributionTests(unittest.TestCase):
    def test_marketplace_and_zip_contain_the_same_skill(self):
        manifest = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
        plugin, = manifest["plugins"]
        skill, = plugin["skills"]
        self.assertEqual(ROOT / plugin["source"] / skill, SKILL)
        self.assertEqual((ROOT / "LICENSE").read_bytes(), (SKILL / "LICENSE").read_bytes())
        with ZipFile(ARCHIVE) as archive:
            self.assertCountEqual(archive.namelist(), ["tracer/" + name for name in FILES])
            for name in FILES:
                self.assertEqual(archive.read("tracer/" + name), (SKILL / name).read_bytes(), name)
            self.assertTrue(archive.getinfo("tracer/scripts/tracer").external_attr >> 16 & 0o111)

    def test_pages_match_logs_and_valid_reviews(self):
        examples = list((ROOT / "examples").glob("*/events.jsonl"))
        self.assertTrue(examples)
        for log in examples:
            folder = log.parent
            with self.subTest(example=folder.name), locked_graph(folder) as (graph, _):
                self.assertTrue(graph.finished)
                saved = versions(folder, graph.events)
                self.assertTrue(saved)
                self.assertEqual(len(saved), len(list((folder / "reviews").glob("*.json"))))
                html = (ROOT / "docs" / (folder.name + ".html")).read_bytes()
                actual = json.loads(html.split(b'id="trace-data">', 1)[1].split(b"</script>", 1)[0])
                self.assertEqual(actual["events"], graph.events)
                self.assertEqual(actual["reviews"], saved)
                self.assertFalse(actual["live"])
                self.assertEqual(html, page(graph.events, directory=folder))
