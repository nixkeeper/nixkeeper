"""The browser audit's data (tests/browser/): the sample and the folder
written from it."""

import json
import os
import tempfile
import unittest

from nixkeeper import datastore, shape
from nixkeeper.naming import slug
from tests.browser import capture, fixture


class Sample(unittest.TestCase):
    def setUp(self):
        self.sample = fixture.load()

    def test_a_row_of_each_kind(self):
        """A new capture keeps a row of each kind the page shows."""
        for kind, test in capture.WANTED.items():
            with self.subTest(kind=kind):
                self.assertTrue(any(test(r) for r in self.sample["rows"]), kind)

    def test_the_named_rows(self):
        names = {r["name"] for r in self.sample["rows"]}
        self.assertLessEqual(set(capture.NAMED), names)

    def test_every_package_instance(self):
        self.assertIs(self.sample["index"].get("allPackages"), True)


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.out = os.path.join(self.dir.name, "data")
        self.sample = fixture.load()

    def read(self, name):
        with open(os.path.join(self.out, name)) as f:
            return json.load(f)

    def test_what_the_page_reads(self):
        fixture.write(self.out, self.sample)
        index = self.read("index.json")
        self.assertEqual(index["packageCount"], len(self.sample["rows"]))
        for name in ("names.json", "facets.json", "maintainers.json", "history.json"):
            with self.subTest(file=name):
                self.assertTrue(os.path.exists(os.path.join(self.out, name)))
        views = index["views"]
        paths = [
            f"views/{name}.json"
            for name, size in views.items()
            if isinstance(size, int) and size
        ]
        paths += [f"views/team/{slug(team)}.json" for team in views["teams"]]
        paths += [f"views/list/{slug(name)}.json" for name in views["lists"]]
        paths += [f"views/set/{name}.json" for name in views["sets"]]
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(view=path):
                self.assertTrue(os.path.exists(os.path.join(self.out, path)))
        names = json.dumps(self.read("names.json"))
        for row in self.sample["rows"]:
            with self.subTest(row=row["name"]):
                self.assertIn(json.dumps(row["name"]), names)

    def test_the_data_matches_its_description(self):
        """shape.py: the sample's rows are what the sync writes today."""
        written = datastore.files(
            {**self.sample["index"], "packages": self.sample["rows"]},
            self.sample["entries"],
            history=self.sample["history"]["points"],
        )
        self.assertFalse(shape.problems(written))
