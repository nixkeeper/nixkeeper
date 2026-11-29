"""GitHub releases from nixkeeper-versions' digest, as worked-out checks."""

import gzip
import io
import json
import unittest
from unittest import mock

from nixkeeper import config
from nixkeeper.changes import is_outdated
from nixkeeper.sources import about, http, releases_digest

NOW = "2026-10-09T06:00:00+00:00"


def entry(version, tag=None, release=None, read="2026-10-09", repo="o/r"):
    found = {"repo": repo, "version": version, "read": read}
    if tag:
        found["tag"] = tag
    if release:
        found["release"] = release
    return found


def row(name, version, status="newest", ref=None, lists=()):
    found = {
        "name": name,
        "attrs": [name],
        "nixVersion": version,
        "nixStatus": status,
        "lists": list(lists),
    }
    if ref:
        found["refVersion"] = ref
    return found


class Result(unittest.TestCase):
    def test_a_release_first(self):
        found = releases_digest.result(entry("2.3.5", tag="2.4.0", release="2.4.0"))
        self.assertEqual(found["version"], "2.4.0")
        self.assertEqual(found["label"], "o/r releases")
        self.assertEqual(found["url"], "https://github.com/o/r/releases")
        self.assertTrue(found["inferred"])
        self.assertEqual(found["checkedAt"], "2026-10-09T00:00:00+00:00")
        self.assertNotIn("tagged", found)

    def test_a_newer_tag_not_released(self):
        found = releases_digest.result(entry("0.21.0", tag="0.22.0", release="0.21.0"))
        self.assertEqual((found["version"], found["tagged"]), ("0.21.0", "0.22.0"))

    def test_tags_only(self):
        found = releases_digest.result(entry("2.1.0", tag="2.1.0"))
        self.assertEqual(found["label"], "o/r tags")
        self.assertIsNone(releases_digest.result(entry("2.1.0")))


class Forges(unittest.TestCase):
    def test_links_on_each_forge(self):
        cases = {
            None: (
                "o/r",
                "https://github.com/o/r/releases",
                "https://github.com/o/r/tags",
            ),
            "gitlab": (
                "gitlab.com/g/sub/r",
                "https://gitlab.com/g/sub/r/-/releases",
                "https://gitlab.com/g/sub/r/-/tags",
            ),
            "forgejo": (
                "codeberg.org/o/r",
                "https://codeberg.org/o/r/releases",
                "https://codeberg.org/o/r/tags",
            ),
        }
        for forge, (repo, releases, tags) in cases.items():
            with self.subTest(forge=forge):
                where = {"forge": forge} if forge else {}
                released = releases_digest.result(
                    {**entry("1.0", release="1.1", repo=repo), **where}
                )
                tagged = releases_digest.result(
                    {**entry("1.0", tag="1.1", repo=repo), **where}
                )
                self.assertEqual((released["url"], tagged["url"]), (releases, tags))

    def test_marked_with_its_forge(self):
        rows = [row("evtest", "1.36")]
        digest = {
            "evtest": {
                **entry("1.36", repo="gitlab.freedesktop.org/libevdev/evtest"),
                "forge": "gitlab",
                "archived": True,
            }
        }
        with mock.patch("sys.stderr", io.StringIO()):
            releases_digest.mark_repos(rows, digest)
        self.assertEqual(
            rows[0]["upstreamRepo"],
            {
                "repo": "gitlab.freedesktop.org/libevdev/evtest",
                "archived": True,
                "forge": "gitlab",
            },
        )


class MarkRepos(unittest.TestCase):
    def test_archived_moved_or_gone(self):
        rows = [
            row("whisky", "2.3.5"),
            row("rename", "1.0"),
            row("python-whois", "0.9.6"),
            row("fine", "3.0"),
        ]
        digest = {
            "whisky": {**entry("2.3.5", release="2.3.5"), "archived": True},
            "rename": {**entry("1.0", tag="1.0", repo="old/r"), "movedTo": "new/r"},
            "python-whois": {
                **entry("0.9.6", repo="DannyCork/python-whois"),
                "gone": True,
            },
            "fine": entry("3.0", tag="3.0"),
        }
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(releases_digest.mark_repos(rows, digest), 3)
        whisky, rename, whois, fine = rows
        self.assertEqual(whisky["upstreamRepo"], {"repo": "o/r", "archived": True})
        self.assertEqual(rename["upstreamRepo"], {"repo": "old/r", "movedTo": "new/r"})
        self.assertEqual(
            whois["upstreamRepo"], {"repo": "DannyCork/python-whois", "gone": True}
        )
        self.assertNotIn("upstreamRepo", fine)

    def test_only_for_nixpkgs_version_and_with_a_digest(self):
        # The source may have moved since the digest's weekly evaluation.
        rows = [row("whisky", "2.4.0")]
        digest = {"whisky": {**entry("2.3.5"), "archived": True}}
        self.assertEqual(releases_digest.mark_repos(rows, digest), 0)
        self.assertEqual(releases_digest.mark_repos(rows, None), 0)
        self.assertNotIn("upstreamRepo", rows[0])


class Apply(unittest.TestCase):
    def test_adds_a_newer_version_never_takes_one_away(self):
        digest = {
            "whisky": entry("2.3.5", tag="2.4.0", release="2.4.0"),
            # Repology outdated, GitHub not: Repology's verdict stays.
            "requests-file": entry("2.1.0", tag="2.1.0"),
        }
        rows = [
            row("whisky", "2.3.5"),
            row("requests-file", "2.1.0", "outdated", "3.0.1", lists=["mine"]),
        ]
        answered = releases_digest.apply(rows, digest, {}, NOW)
        whisky, requests_file = rows
        self.assertEqual(answered, {"whisky", "requests-file"})
        self.assertTrue(is_outdated(whisky))
        self.assertEqual(whisky["refVersion"], "2.4.0")
        self.assertEqual(whisky["nixStatus"], "newest")  # Repology's, kept
        self.assertTrue(is_outdated(requests_file))
        self.assertEqual(requests_file["refVersion"], "3.0.1")

    def test_up_to_date_only_for_the_lists(self):
        digest = {"a": entry("1.0", tag="1.0"), "b": entry("1.0", tag="1.0")}
        rows = [row("a", "1.0", lists=["mine"]), row("b", "1.0")]
        self.assertEqual(releases_digest.apply(rows, digest, {}, NOW), {"a"})
        self.assertFalse(rows[0]["upstream"]["newer"])
        self.assertNotIn("upstream", rows[1])  # it adds nothing there

    def test_up_to_date_when_only_nixpkgs_packages_it(self):
        """python313Packages.pbar2, 2026-10-23: Repology's "unique", no other
        repository; GitHub's release is the one thing to compare with."""
        digest = {"pbar2": entry("2.2.1", tag="2.2.1", release="2.2.1")}
        rows = [row("pbar2", "2.2.1", status="unique")]
        rows[0]["onlyNixpkgs"] = True
        self.assertEqual(releases_digest.apply(rows, digest, {}, NOW), {"pbar2"})
        self.assertFalse(rows[0]["upstream"]["newer"])

    def test_up_to_date_when_repology_names_nothing(self):
        """reframe, 2026-11-10: Repology calls it outdated without a newer
        version (AUR has it too, so it isn't onlyNixpkgs)."""
        digest = {"reframe": entry("1.21.0", tag="1.21.0", release="1.21.0")}
        rows = [row("reframe", "1.21.0", "outdated")]
        self.assertEqual(releases_digest.apply(rows, digest, {}, NOW), {"reframe"})
        self.assertFalse(is_outdated(rows[0]))
        self.assertEqual(rows[0]["repologySaid"], {"status": "outdated"})

    def test_not_trusted_or_not_its_own(self):
        digest = {
            # Bumped since the digest's evaluation: another tag scheme maybe.
            "bumped": entry("1.0", tag="1.1"),
            # The scheme matches another series: older than nixpkgs'.
            "older": entry("2.9.1", tag="2.7.0"),
            # A rule of its own wins.
            "ruled": entry("1.0", tag="2.0"),
            # A list's package read too long ago: the sync checks it.
            "stale": entry("1.0", tag="2.0", read="2026-10-06"),
            # Released for each version of the prover: waits on nixpkgs'.
            "rocqPackages.metarocq": entry("1.5.1-9.1", tag="1.5.1-9.2"),
        }
        rows = [
            row("bumped", "1.0.1"),
            row("older", "2.9.1"),
            row("ruled", "1.0"),
            row("stale", "1.0", lists=["mine"]),
            row("rocqPackages.metarocq", "1.5.1-9.1"),
        ]
        answered = releases_digest.apply(rows, digest, {"ruled": {}}, NOW)
        self.assertEqual(answered, set())
        self.assertFalse(any("upstream" in r for r in rows))

    def test_nothing_without_a_digest(self):
        self.assertEqual(releases_digest.apply([row("a", "1")], None, {}, NOW), set())


def pin(version, status="behind", behind=3, last="2026-10-20", **found):
    return {
        **entry(version, **found),
        "commit": "b" * 40,
        "branch": {"status": status, "ahead": 0, "behind": behind, "lastCommit": last},
    }


class Pins(unittest.TestCase):
    def test_commits_since_are_only_shown(self):
        found = releases_digest.pin_result(
            pin("0-unstable-2025-07-27", behind=8, last="2026-03-02"),
            "0-unstable-2025-07-27",
        )
        self.assertEqual(
            found,
            {
                "repo": "o/r",
                "inferred": True,
                "digest": "releases",
                "checkedAt": "2026-10-09T00:00:00+00:00",
                "version": "0-unstable-2026-03-02",
                "newer": False,
                "behind": 8,
                "label": "o/r default branch",
                "url": "https://github.com/o/r/commits",
            },
        )
        # The default branch's newest commit: nixpkgs' version.
        same = releases_digest.pin_result(
            pin("0-unstable-2022-06-13", "identical", 0, "2022-06-13"),
            "0-unstable-2022-06-13",
        )
        self.assertEqual(
            (same["version"], same["behind"]), ("0-unstable-2022-06-13", 0)
        )

    def test_another_branch_or_not_compared(self):
        for status in ("ahead", "diverged", "unknown"):
            self.assertIsNone(
                releases_digest.pin_result(pin("0-unstable-2026-07-05", status), "x"),
                status,
            )

    def test_a_release_since(self):
        cases = {
            # Newer than the release its version starts from.
            ("2.5-unstable-2025-01-14", "2.6", "2025-03-18", "behind"): "2.6",
            # The one it starts from, released after (fsrs4anki-helper).
            ("26.06.12-unstable-2026-06-08", "26.06.12", "2026-06-12", "behind"): None,
            # Without one: published after the pin.
            ("0-unstable-2024-10-16", "0.4.0", "2025-04-08", "behind"): "0.4.0",
            # Published before it: the pin has it.
            ("0-unstable-2024-10-16", "0.3.0", "2024-01-02", "behind"): None,
            ("2.5-unstable-2025-01-14", "2.6", "2024-12-01", "behind"): None,
            # The pin is the branch's newest commit: it has every release.
            ("0-unstable-2024-03-26", "0.0.1", "2026-05-20", "identical"): None,
        }
        for (version, release, at, status), expected in cases.items():
            found = {**pin(version, status, release=release), "releasedAt": at}
            self.assertEqual(releases_digest.release_since(found), expected, version)
        # A tag alone has no date: it can be older than the pin.
        tagged = pin("8.3-unstable-2021-12-11", tag="9.5")
        self.assertIsNone(releases_digest.release_since(tagged))

    def test_a_release_before(self):
        cases = {
            # Published on or before the pin's date, on the default branch.
            ("0-unstable-2026-06-25", "5.5", "2024-05-19", "identical"): "5.5",
            ("0-unstable-2024-10-16", "0.3.0", "2024-10-16", "behind"): "0.3.0",
            # After it, or the pin on another branch.
            ("0-unstable-2024-10-16", "0.4.0", "2025-04-08", "behind"): None,
            ("0-unstable-2024-10-16", "0.3.0", "2024-01-02", "diverged"): None,
        }
        for (version, release, at, status), expected in cases.items():
            found = {**pin(version, status, release=release), "releasedAt": at}
            self.assertEqual(releases_digest.release_before(found), expected, version)
        # A tag alone has no date.
        self.assertIsNone(
            releases_digest.release_before(pin("0-unstable-2021-12-11", tag="9.5"))
        )
        mrboom = {
            **pin("0-unstable-2026-06-25", "identical", 0, "2026-06-25", release="5.5")
        }
        mrboom["releasedAt"] = "2024-05-19"
        found = releases_digest.pin_result(mrboom, "0-unstable-2026-06-25")
        self.assertEqual((found["newer"], found["hasRelease"]), (False, "5.5"))

    def test_outdated_on_a_release_since_only(self):
        released = {**pin("0-unstable-2024-10-16", release="0.4.0")}
        released["releasedAt"] = "2025-04-08"
        digest = {
            "autoenv": released,
            "extrakto": pin("0-unstable-2025-07-27", behind=8),
            "SDL_image": pin("1.2.12-unstable-2026-07-05", "diverged"),
        }
        rows = [
            row("autoenv", "0-unstable-2024-10-16"),
            row("extrakto", "0-unstable-2025-07-27"),
            row("SDL_image", "1.2.12-unstable-2026-07-05"),
        ]
        answered = releases_digest.apply(rows, digest, {}, NOW)
        autoenv, extrakto, sdl = rows
        # Every pin's commits since, on the lists or not.
        self.assertEqual(answered, {"autoenv", "extrakto"})
        self.assertTrue(is_outdated(autoenv))
        self.assertEqual(autoenv["refVersion"], "0.4.0")
        self.assertEqual(autoenv["upstream"]["label"], "o/r releases")
        self.assertFalse(is_outdated(extrakto))
        self.assertEqual(extrakto["upstream"]["behind"], 8)
        self.assertNotIn("upstream", sdl)

    def test_marked_as_the_others(self):
        archived = {**pin("0-unstable-2026-07-05"), "archived": True}
        rows = [row("p", "0-unstable-2026-07-05")]
        self.assertEqual(releases_digest.mark_repos(rows, {"p": archived}), 1)
        self.assertEqual(rows[0]["upstreamRepo"], {"repo": "o/r", "archived": True})


class Load(unittest.TestCase):
    def setUp(self):
        self.noted = self.enterContext(about.collecting())

    def serve(self, fetched, elsewhere=None, pins=None):
        body = gzip.compress(
            json.dumps(
                {
                    "format": 1,
                    "fetchedAt": fetched,
                    "packages": {"whisky": entry("2.3.5", tag="2.4.0")},
                    **({"elsewhere": elsewhere} if elsewhere else {}),
                    **({"pins": pins} if pins else {}),
                }
            ).encode()
        )
        return (
            mock.patch.object(config, "VERSIONS_DIGEST_URL", "https://example.org/d/"),
            mock.patch.object(http, "get_bytes", return_value=body),
            mock.patch("sys.stderr", io.StringIO()),
        )

    def test_current(self):
        a, b, c = self.serve("2026-10-09T04:15:39+00:00")
        with a, b, c:
            found = releases_digest.load(NOW)
        self.assertEqual(list(found), ["whisky"])
        self.assertEqual(
            self.noted["releases"],
            {"used": True, "at": "2026-10-09T04:15:39+00:00", "packages": 1},
        )

    def test_other_forges_too(self):
        lab = {
            **entry("4.2.2", tag="4.3", repo="invent.kde.org/office/tellico"),
            "forge": "gitlab",
        }
        a, b, c = self.serve("2026-10-09T04:15:39+00:00", {"tellico": lab})
        with a, b, c:
            found = releases_digest.load(NOW)
        self.assertEqual(sorted(found), ["tellico", "whisky"])
        self.assertEqual(self.noted["releases"]["elsewhere"], 1)

    def test_pins_too(self):
        pins = {"extrakto": pin("0-unstable-2025-07-27")}
        a, b, c = self.serve("2026-10-09T04:15:39+00:00", pins=pins)
        with a, b, c:
            found = releases_digest.load(NOW)
        self.assertEqual(sorted(found), ["extrakto", "whisky"])
        self.assertEqual(self.noted["releases"]["pins"], 1)

    def test_too_old(self):
        a, b, c = self.serve("2026-10-06T04:15:39+00:00")
        with a, b, c:
            self.assertIsNone(releases_digest.load(NOW))
        self.assertFalse(self.noted["releases"]["used"])


if __name__ == "__main__":
    unittest.main()
