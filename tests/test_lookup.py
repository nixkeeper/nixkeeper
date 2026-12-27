import io
import json
import os
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta
from unittest import mock

from nixkeeper import lookup, schedule
from nixkeeper.history import PreviousRun, load_previous_run
from nixkeeper.lookup import collect_projects
from nixkeeper.rows import build_rows
from nixkeeper.sources import about, versions_digest
from tests.helpers import nix, other


class CollectProjects(unittest.TestCase):
    def setUp(self):
        self.noted = self.enterContext(about.collecting())
        patcher = mock.patch("sys.stderr", io.StringIO())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.known = {}  # fallback name -> the known project resolve was given

    def write_previous(
        self, packages, checked_at="2026-09-20T06:00:00+00:00", files=None
    ):
        with open(os.path.join(self.dir.name, "index.json"), "w") as f:
            json.dump({"checkedAt": checked_at, "packages": packages}, f)
        for name, entries in (files or {}).items():
            with open(os.path.join(self.dir.name, name), "w") as f:
                json.dump(entries, f)
        return load_previous_run(self.dir.name)

    def collect(self, wanted, previous, answers):
        """answers: fallback name -> (project, entries), or an exception."""

        def resolve(fallback, attrs, known=None):
            self.known[fallback] = known
            answer = answers[fallback]
            if isinstance(answer, Exception):
                raise answer
            return answer

        return collect_projects(wanted, previous, resolve, self.dir.name)

    def test_attrs_resolving_to_one_project_merge(self):
        entries = [nix("wesnoth", "1.18.8", "newest")]
        projects = self.collect(
            {
                "wesnoth": (["wesnoth"], "wesnoth"),
                "wesnoth-devel": (["wesnoth-devel"], "wesnoth-devel"),
            },
            PreviousRun({"packages": []}),
            {"wesnoth": ("wesnoth", entries), "wesnoth-devel": ("wesnoth", entries)},
        )
        self.assertEqual(list(projects), ["wesnoth"])
        self.assertEqual(projects["wesnoth"]["attrs"], ["wesnoth", "wesnoth-devel"])

    def test_the_last_runs_project_is_passed_on(self):
        previous = PreviousRun(
            {
                "packages": [
                    {"name": "wesnoth", "project": "wesnoth", "attrs": ["wesnoth"]},
                    {"name": "nope", "project": None, "attrs": []},
                ]
            }
        )
        entries = [nix("wesnoth", "1.18.8", "newest")]
        self.collect(
            {
                "wesnoth": (["wesnoth"], "wesnoth"),
                "unciv": (["unciv"], "unciv"),
                "nope": ([], "nope"),
            },
            previous,
            {
                "wesnoth": ("wesnoth", entries),
                "unciv": ("unciv", [nix("unciv", "4", "newest")]),
                "nope": (None, None),
            },
        )
        self.assertEqual(
            self.known, {"wesnoth": "wesnoth", "unciv": None, "nope": None}
        )

    def test_unknown_to_repology_keyed_by_name(self):
        projects = self.collect(
            {"nope": ([], "nope")},
            PreviousRun({"packages": []}),
            {"nope": (None, None)},
        )
        self.assertEqual(projects["nope"]["project"], None)
        self.assertEqual(projects["nope"]["entries"], [])

    def test_failed_lookup_reuses_previous_data(self):
        entries = [nix("wesnoth", "1.18.8", "newest")]
        previous = self.write_previous(
            [
                {
                    "name": "wesnoth",
                    "searchTerm": "wesnoth",
                    "attrs": ["wesnoth"],
                    "project": "wesnoth",
                    "dataFile": "wesnoth.json",
                }
            ],
            files={"wesnoth.json": entries},
        )
        projects = self.collect(
            {
                "wesnoth": (["wesnoth"], "wesnoth"),
                "bbedit": (["bbedit"], "bbedit"),
                "fzssh": (["fzssh"], "fzssh"),
            },
            previous,
            {
                "wesnoth": urllib.error.URLError("down"),
                "bbedit": ("bbedit", []),
                "fzssh": ("fzssh", []),
            },
        )
        self.assertEqual(projects["wesnoth"]["entries"], entries)
        self.assertEqual(projects["wesnoth"]["staleSince"], "2026-09-20T06:00:00+00:00")
        self.assertNotIn("staleSince", projects["bbedit"])

    def test_repeated_failure_keeps_original_date(self):
        previous = self.write_previous(
            [
                {
                    "name": "wesnoth",
                    "attrs": ["wesnoth"],
                    "project": "wesnoth",
                    "dataFile": "wesnoth.json",
                    "staleSince": "2026-09-01T06:00:00+00:00",
                }
            ],
            files={"wesnoth.json": []},
        )
        projects = self.collect(
            {
                "wesnoth": (["wesnoth"], "wesnoth"),
                "bbedit": (["bbedit"], "bbedit"),
                "fzssh": (["fzssh"], "fzssh"),
            },
            previous,
            {
                "wesnoth": OSError("down"),
                "bbedit": ("bbedit", []),
                "fzssh": ("fzssh", []),
            },
        )
        self.assertEqual(projects["wesnoth"]["staleSince"], "2026-09-01T06:00:00+00:00")

    def test_failed_lookup_without_previous_data_is_kept_unlisted(self):
        projects = self.collect(
            {
                "new": (["new"], "new"),
                "bbedit": (["bbedit"], "bbedit"),
                "fzssh": (["fzssh"], "fzssh"),
            },
            PreviousRun({"packages": []}),
            {"new": OSError("down"), "bbedit": ("bbedit", []), "fzssh": ("fzssh", [])},
        )
        self.assertEqual(sorted(projects), ["bbedit", "fzssh", "unlisted:new"])
        # Not dropped from the run: shown as not on Repology, saying why.
        self.assertEqual(
            (
                projects["unlisted:new"]["unlisted"],
                projects["unlisted:new"]["lookupFailed"],
            ),
            (True, True),
        )

    def test_repology_down_the_sync_goes_on(self):
        # Every lookup failing (it used to stop the sync): each keeps what it
        # had, and the sources panel says so.
        wanted = {n: ([n], n) for n in "abc"}
        previous = self.write_previous(
            [
                {
                    "name": "a",
                    "searchTerm": "a",
                    "attrs": ["a"],
                    "project": "a",
                    "dataFile": "a.json",
                }
            ],
            files={"a.json": [nix("a", "1", "newest")]},
        )
        projects = self.collect(wanted, previous, {n: OSError("down") for n in "abc"})
        self.assertEqual(sorted(projects), ["a", "unlisted:b", "unlisted:c"])
        self.assertEqual(projects["a"]["entries"], [nix("a", "1", "newest")])
        self.assertIn("3 of 3 lookups failed", self.noted["repology"]["why"])

    def test_a_stale_digest_answers_where_repology_cant(self):
        stale = versions_digest.Stale(
            {"a": ("a", [nix("a", "2", "newest")], "2026-09-30")}
        )
        wanted = {"a": (["a"], "a")}
        # Repology answers: it's asked first, the stale digest left alone.
        projects = collect_projects(
            wanted,
            PreviousRun({"packages": []}),
            lambda *_: ("a", [nix("a", "3", "newest")]),
            self.dir.name,
            nixpkgs={"a": {"version": "3"}},
            now="2026-10-08T06:00:00+00:00",
            digest=stale,
        )
        self.assertEqual(projects["a"]["entries"][0]["version"], "3")
        # It doesn't: the digest's versions, as of the day it read them.

        def down(*_):
            raise OSError("down")

        projects = collect_projects(
            wanted,
            PreviousRun({"packages": []}),
            down,
            self.dir.name,
            nixpkgs={"a": {"version": "3"}},
            now="2026-10-08T06:00:00+00:00",
            digest=stale,
        )
        self.assertEqual(projects["a"]["entries"][0]["version"], "2")
        self.assertEqual(projects["a"]["staleSince"], "2026-09-30T00:00:00+00:00")

    def test_past_the_time_limit_the_last_versions_are_kept(self):
        previous = self.write_previous(
            [
                {
                    "name": n,
                    "project": n,
                    "attrs": [n],
                    "dataFile": f"{n}.json",
                    "repologyCheckedAt": "2026-09-18T06:00:00+00:00",
                }
                for n in ("a", "b")
            ]
            # Its first lookup failed: a row, but no versions.
            + [{"name": "d", "project": None, "attrs": ["d"], "lookupFailed": True}],
            files={
                "a.json": [nix("a", "1", "newest")],
                "b.json": [nix("b", "1", "newest")],
            },
        )
        digest = versions_digest.Stale(
            {"c": ("c", [nix("c", "1", "newest")], "2026-09-30")}
        )
        clock = [0]
        asked = []

        def resolve(fallback, attrs, known=None):
            asked.append(fallback)
            clock[0] += 61
            return fallback, [nix(fallback, "2", "newest")]

        out = io.StringIO()
        with (
            mock.patch("time.monotonic", lambda: clock[0]),
            mock.patch("sys.stderr", out),
        ):
            projects = collect_projects(
                {n: ([n], n) for n in ("a", "b", "c", "d", "new")},
                previous,
                resolve,
                self.dir.name,
                digest=digest,
                lookup_seconds=60,
            )
        # These have no versions to keep: they're looked up all the same.
        self.assertEqual(asked, ["a", "d", "new"])
        versions = {n: p["entries"][0]["version"] for n, p in projects.items()}
        self.assertEqual(versions, {"a": "2", "b": "1", "c": "1", "d": "2", "new": "2"})
        self.assertNotIn("staleSince", projects["a"])
        # When Repology's data was read, not the last sync's time.
        self.assertEqual(projects["b"]["staleSince"], "2026-09-18T06:00:00+00:00")
        self.assertEqual(projects["c"]["staleSince"], "2026-09-30T00:00:00+00:00")
        self.assertIn("2 packages keep their last versions", out.getvalue())

    def test_failing_again_with_no_data_stays_not_looked_up(self):
        previous = self.write_previous(
            [{"name": "d", "project": None, "attrs": ["d"], "lookupFailed": True}]
        )
        projects = self.collect({"d": (["d"], "d")}, previous, {"d": OSError("down")})
        self.assertTrue(projects["unlisted:d"]["lookupFailed"])
        self.assertNotIn("staleSince", projects["unlisted:d"])


class LookupDue(unittest.TestCase):
    NOW = "2026-10-05T06:00:00+00:00"
    NIXPKGS = {"unciv": {"version": "4.22.1"}}

    def rows(self, hours, **row):
        checked = datetime.fromisoformat(self.NOW) - timedelta(hours=hours)
        return [
            {
                "attrs": ["unciv"],
                "nixVersion": "4.22.1",
                "nixStatus": "outdated",
                "repologyCheckedAt": checked.isoformat(),
                **row,
            }
        ]

    def test_outdated_looked_up_daily_not_every_sync(self):
        self.assertFalse(lookup.due("unciv", self.rows(3), self.NIXPKGS, self.NOW))
        self.assertTrue(lookup.due("unciv", self.rows(22), self.NIXPKGS, self.NOW))
        # nixpkgs moved since: at once.
        moved = {"unciv": {"version": "4.22.5"}}
        self.assertTrue(lookup.due("unciv", self.rows(3), moved, self.NOW))


class QuietLookups(unittest.TestCase):
    """Packages with nothing going on are looked up on Repology every
    QUIET_DAYS (schedule.py), keeping the last run's data in between."""

    NOW = "2026-10-05T06:00:00+00:00"

    def setUp(self):
        patcher = mock.patch("sys.stderr", io.StringIO())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def not_its_day(self, name="unciv"):
        when = datetime.fromisoformat(self.NOW)
        while schedule.slot(name, when):
            when += timedelta(days=1)
        return when.isoformat()

    def previous(self, now, **row):
        """unciv as a sync a day before now left it, with its Repology file."""
        entries = [nix("unciv", "4.22.1", "newest"), other("arch", "4.22.1", "newest")]
        with open(os.path.join(self.dir.name, "unciv.json"), "w") as f:
            json.dump(entries, f)
        checked = (datetime.fromisoformat(now) - timedelta(days=1)).isoformat()
        return PreviousRun(
            {
                "packages": [
                    {
                        "name": "unciv",
                        "attrs": ["unciv"],
                        "project": "unciv",
                        "dataFile": "unciv.json",
                        "nixVersion": "4.22.1",
                        "nixStatus": "newest",
                        "repologyCheckedAt": checked,
                        **row,
                    }
                ]
            }
        )

    def collect(self, previous, now, version="4.22.1", wanted=None):
        """(projects, the pnames looked up)."""
        asked = []
        fresh = [nix("unciv", version, "newest"), other("arch", "4.22.6", "newest")]

        def resolve(fallback, attrs, known=None):
            asked.append(fallback)
            return "unciv", fresh

        nixpkgs = {
            "unciv": {"version": version},
            "unciv-unwrapped": {"version": version},
        }
        projects = collect_projects(
            wanted or {"unciv": (["unciv"], "unciv")},
            previous,
            resolve,
            self.dir.name,
            nixpkgs=nixpkgs,
            now=now,
        )
        return projects, asked

    def test_nothing_going_on_isnt_looked_up(self):
        now = self.not_its_day()
        previous = self.previous(now)
        projects, asked = self.collect(previous, now)
        self.assertEqual(asked, [])
        unciv = projects["unciv"]
        self.assertEqual(
            unciv["checkedAt"], previous["packages"][0]["repologyCheckedAt"]
        )
        self.assertEqual([e["version"] for e in unciv["entries"]], ["4.22.1", "4.22.1"])
        self.assertNotIn("staleSince", unciv)

    def test_something_going_on_is_looked_up(self):
        now = self.not_its_day()
        for name, row, version in (
            ("never dated", {"repologyCheckedAt": None}, "4.22.1"),
            ("failed last time", {"staleSince": now}, "4.22.1"),
            ("outdated", {"nixStatus": "outdated"}, "4.22.1"),
            ("vulnerable", {"nixVulnerable": True}, "4.22.1"),
            ("nixpkgs moved", {}, "4.22.5"),
        ):
            with self.subTest(name):
                projects, asked = self.collect(self.previous(now, **row), now, version)
                self.assertEqual(asked, ["unciv"])
                self.assertEqual(projects["unciv"]["checkedAt"], now)

    def test_new_packages_are_looked_up(self):
        _, asked = self.collect(PreviousRun({"packages": []}), self.NOW)
        self.assertEqual(asked, ["unciv"])

    def test_three_days_on_it_is_looked_up(self):
        now = self.not_its_day()
        checked = (datetime.fromisoformat(now) - timedelta(days=3)).isoformat()
        _, asked = self.collect(self.previous(now, repologyCheckedAt=checked), now)
        self.assertEqual(asked, ["unciv"])

    def test_without_its_file_its_looked_up(self):
        now = self.not_its_day()
        previous = self.previous(now)
        os.remove(os.path.join(self.dir.name, "unciv.json"))
        _, asked = self.collect(previous, now)
        self.assertEqual(asked, ["unciv"])

    def test_one_project_takes_its_freshest_lookup(self):
        # unciv quiet, unciv-unwrapped new: the same project, looked up fresh.
        now = self.not_its_day()
        projects, asked = self.collect(
            self.previous(now),
            now,
            wanted={
                "unciv": (["unciv"], "unciv"),
                "unciv-unwrapped": (["unciv-unwrapped"], "unciv-unwrapped"),
            },
        )
        self.assertEqual(asked, ["unciv-unwrapped"])
        unciv = projects["unciv"]
        self.assertEqual(unciv["attrs"], ["unciv", "unciv-unwrapped"])
        self.assertEqual(unciv["checkedAt"], now)
        self.assertIn("4.22.6", [e["version"] for e in unciv["entries"]])

    def test_without_the_time_everything_is_looked_up(self):
        # As before the schedule (and in community-check).
        previous = self.previous(self.NOW)
        asked = []

        def resolve(fallback, attrs, known=None):
            asked.append(fallback)
            return "unciv", []

        collect_projects(
            {"unciv": (["unciv"], "unciv")}, previous, resolve, self.dir.name
        )
        self.assertEqual(asked, ["unciv"])

    def test_rows_say_when(self):
        projects, _ = self.collect(PreviousRun({"packages": []}), self.NOW)
        (row,) = build_rows(projects, {})
        self.assertEqual(row["repologyCheckedAt"], self.NOW)
