"""Work out each row's state, and what changed since the previous run.

The state is whether a row is outdated, waiting for the channel, failing or
vulnerable; the counts and the notifications go by it. diff() compares two
runs' rows for the notifications.
"""

import re

from . import config
from .shape import Row
from .versions import is_newer, version_key


def is_outdated(row: Row):
    """Return whether a row is outdated.

    It is when Repology says so, when nixkeeper's own update check found a
    release Repology hasn't seen yet, when master already has a newer
    version (ahead_on_master), or when it's a devel variant that has fallen
    behind (behind_as_devel).
    """
    return (
        row.get("nixStatus") in config.OUTDATED_STATUSES
        or bool((row.get("upstream") or {}).get("newer"))
        or ahead_on_master(row)
        or behind_as_devel(row)
    )


def behind_as_devel(row: Row):
    """Return whether a devel variant (a beta) has fallen behind.

    Repology calls it legacy because the stable variant is newer, but it's
    behind when a newer devel version is out elsewhere. Unlike a kept older
    series, a beta that has fallen behind is still an update to make.
    """
    return (
        row.get("nixStatus") == config.KEPT
        and bool(row.get("devel"))
        and is_newer(row.get("refVersion") or "", row.get("nixVersion"))
    )


# A pre-release's suffix, which Repology keeps in nixpkgs' version.
PRE_RELEASE = re.compile(r"(?i)(a|b|c|alpha|beta|rc|pre|preview|dev|snapshot)")
# Any other suffix of letters, which Repology leaves out of nixpkgs' version
# (firefox-esr's 153.5.1esr is 153.5.1 there).
SUFFIX = re.compile(r"[A-Za-z]+")


def same_release(version, channel):
    """Return whether version is channel's release with a suffix Repology drops.

    153.5.1esr is 153.5.1's release, not a newer one.
    """
    rest = (version or "").removeprefix(channel or "\0")
    return (
        bool(channel)
        and rest != version
        and bool(SUFFIX.fullmatch(rest))
        and not PRE_RELEASE.fullmatch(rest)
    )


def ahead_on_master(row: Row):
    """Return whether Hydra's build of master is newer than the channel's version.

    Someone has packaged a newer release then, so there is one, whether or
    not Repology or an update check has seen it yet. The channel's release
    with a suffix Repology drops doesn't count: firefox-esr's 153.5.1esr
    against its 153.5.1 read as on master, and as outdated against
    Firefox's 158.0.1 (2026-10-23).
    """
    master = row.get("master") or ""
    return is_newer(master, row.get("nixVersion")) and not same_release(
        master, row.get("nixVersion")
    )


def on_master(row: Row):
    """Return the version master has, when it's ahead of the channel, or None.

    That's the higher of what Hydra built there ("master") and what an
    update PR merged into master brings ("masterPR", known before Hydra has
    built it). The channel's release with a suffix Repology drops doesn't
    count (same_release).
    """
    versions = [row.get("master"), (row.get("masterPR") or {}).get("to")]
    versions = [v for v in versions if v and not same_release(v, row.get("nixVersion"))]
    return max(versions, key=version_key, default=None)


def waiting_for_channel(row: Row):
    """Return whether a row is outdated only until the channel catches up.

    Master already has the version it's compared with, or a newer one: the
    update is merged, and only waits for nixos-unstable to catch up,
    usually a few days. There's nothing to do but wait.
    """
    master = on_master(row)
    return (
        is_outdated(row)
        and bool(master)
        and not is_newer(row.get("refVersion") or "", master)
    )


def on_branch(row: Row):
    """Return whether a row is outdated only until its set's branch is merged.

    The branch that updates its set before master (haskell-updates; the
    row's "branch") already has the version it's compared with, or a newer
    one: it's waiting for the branch's merge into master.
    """
    version = (row.get("branch") or {}).get("version")
    return (
        is_outdated(row)
        and bool(version)
        and not is_newer(row.get("refVersion") or "", version)
    )


def failed_builds(row: Row):
    """Return the row's builds that failed."""
    return [b for b in row.get("builds") or [] if b["status"] == "failed"]


def missing_deps(build):
    """Return the dependencies a failed build's version bounds rule out.

    That's Cabal's list (nixkeeper-hydra's missingDeps), by name only.

    Returns:
        The names, in Cabal's order (["QuickCheck", "base"]).
    """
    return [d.split()[0] for d in build.get("missingDeps") or [] if d.split()]


def held_back_by(row: Row):
    """Return the dependencies whose versions hold the row's failed builds back.

    Returns:
        The names, each once, sorted.
    """
    return sorted({d for b in failed_builds(row) for d in missing_deps(b)})


def broken_builds(row: Row):
    """Return the row's builds nixpkgs marks broken.

    They're known failures, so they don't count as failed.
    """
    return [b for b in row.get("builds") or [] if b["status"] == "broken"]


def is_marked_broken(row: Row):
    """Return whether nixpkgs marks the row broken anywhere.

    That's the package index's meta.broken (markedBroken), a build marked
    broken, or meta.broken evaluated for a system it has no Hydra job on
    (brokenOn).
    """
    return bool(row.get("markedBroken") or broken_builds(row) or row.get("brokenOn"))


def build_label(row: Row, build):
    """Return a job's name, as the notifications write it.

    That's its platform, with its attribute when it isn't the row's own
    (heroic-unwrapped, in the heroic row).
    """
    if build["attr"] == row["name"]:
        return build["system"]
    return f"{build['attr']} on {build['system']}"


# The verdicts in a row's "vulnerabilities" that make it vulnerable
# (sources/vulnerabilities_digest.py's COUNTED). "byVersion" is what
# "affected" was called before nixkeeper checked every version itself
# (2026-10-08).
COUNTED_VULNERABILITIES = ("affected", "byVersion", "tracker", "wontFix", "osv")


def counted_vulnerabilities(row: Row):
    """Return the ids of a row's CVEs and advisories that count."""
    return [
        v["id"]
        for v in row.get("vulnerabilities") or []
        if v["verdict"] in COUNTED_VULNERABILITIES
    ]


def is_vulnerable(row: Row):
    """Return whether a row counts as vulnerable, by any of its sources.

    It does when nixpkgs itself marks it insecure (markedInsecure), when
    one of its CVEs or advisories from nixkeeper-vulnerabilities counts
    ("vulnerabilities"), or when Repology flags nixpkgs' version
    (nixVulnerable). Repology's flag counts even where the digest has
    entries: the tracker's cover some of a package's CVEs, not necessarily
    Repology's (firefox-esr, 2026-10-08: one old CVE).
    """
    return bool(
        row.get("markedInsecure")
        or row.get("nixVulnerable")
        or any(
            v["verdict"] in COUNTED_VULNERABILITIES
            for v in row.get("vulnerabilities") or []
        )
    )


def build_failure(row: Row, build):
    """Return a failed build's reason, as failures() lists it."""
    return f"build failure on {build_label(row, build)}"


# failures()'s reasons other than a build.
NOT_IN_NIXPKGS = "not in nixpkgs"
UPDATE_FAILURE = "update failure reported"


def failures(row: Row):
    """Return why a row counts as failed, or [] when it doesn't.

    That's what the page's red "failed" filter goes by.
    """
    reasons = []
    if row.get("nixStatus") == "missing":
        reasons.append(NOT_IN_NIXPKGS)
    for build in failed_builds(row):
        reasons.append(build_failure(row, build))
    if row.get("updateFailure"):
        reasons.append(UPDATE_FAILURE)
    return reasons


# The changes that notify (posted as a comment), then those only listed in
# the status issue: good news and bookkeeping shouldn't ping anyone.
NOTIFY = ("outdated", "failed", "vulnerable", "notRefreshed")
QUIET = ("caughtUp", "fixed", "broken", "refreshed", "added", "removed")

# What a source that couldn't be refreshed means for the row, as the status
# issue says it.
STALE_LABELS = {
    "repology": "Repology lookup failed",
    "upstream": "nixkeeper's update check failing (package-lists/update-checks.nix)",
    "builds": "Hydra builds not refreshed",
    "update": "nixpkgs-update logs not refreshed",
}


def stale_sources(row: Row):
    """Return which of the row's sources couldn't be refreshed on its run."""
    sources = set(row.get("notRefreshed") or {})
    if row.get("staleSince"):
        sources.add("repology")
    return sources


def diff(previous, rows):
    """Sort the rows by their changes since the previous run.

    A package new to tracking only counts as added: on the first run, or
    for a newly listed package that's already outdated, its state isn't
    news.

    Returns:
        {kind: rows} for each kind in NOTIFY and QUIET; for "removed", the
        names of the packages no longer tracked. Also "newFailures":
        {name: its new reasons (failures)} for the rows in "failed".
    """
    before = {row["name"]: row for row in previous["packages"]}
    names = {row["name"] for row in rows}
    changes = {kind: [] for kind in NOTIFY + QUIET}
    changes["newFailures"] = {}
    for row in rows:
        old = before.get(row["name"])
        if old is None:
            changes["added"].append(row)
            continue
        # Already fixed on master (updated before this sync noticed): not news.
        if is_outdated(row) and not is_outdated(old) and not waiting_for_channel(row):
            changes["outdated"].append(row)
        if is_outdated(old) and not is_outdated(row):
            changes["caughtUp"].append(row)
        # Per reason, so a second platform starting to fail is news too.
        now_failing, was_failing = set(failures(row)), set(failures(old))
        if now_failing - was_failing:
            changes["failed"].append(row)
            changes["newFailures"][row["name"]] = now_failing - was_failing
        newly_broken = {build_label(row, b) for b in broken_builds(row)} - {
            build_label(old, b) for b in broken_builds(old)
        }
        if newly_broken:
            changes["broken"].append(row)
        # A failure nixpkgs now marks broken isn't fixed, just acknowledged.
        elif was_failing and not now_failing:
            changes["fixed"].append(row)
        # Newly vulnerable, or vulnerable to a CVE it wasn't before.
        if is_vulnerable(row) and (
            not is_vulnerable(old)
            or set(counted_vulnerabilities(row)) - set(counted_vulnerabilities(old))
        ):
            changes["vulnerable"].append(row)
        # Per source: Hydra failing too, a day after an update check, is news.
        now_stale, was_stale = stale_sources(row), stale_sources(old)
        if now_stale - was_stale:
            changes["notRefreshed"].append(row)
        if was_stale - now_stale:
            changes["refreshed"].append(row)
    changes["removed"] = sorted(name for name in before if name not in names)
    return changes


def should_notify(changes):
    """Return whether any of changes is of a kind that notifies (NOTIFY)."""
    return any(changes[kind] for kind in NOTIFY)
