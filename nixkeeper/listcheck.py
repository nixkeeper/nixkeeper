"""Find mistakes in the package lists that would otherwise go unnoticed.

They are: a maintainer handle no package lists (a typo tracks nothing,
silently), an extra package nixpkgs doesn't have, an update check or
ignore rule for a package that isn't tracked, a page theme the page
doesn't have, a setting with a value the sync can't use, and lists that
track too many packages. They're checked at every sync, against the
channel's package index it has loaded anyway; the repository's `nix flake
check` does the same before anything runs (nix/package-lists.nix).

The sync prints them and writes them to the data ("listProblems"), and the
page shows them above the table, except on the community instance
(allPackages), where the status page's issue tells the lists' keepers.
"""

from . import follows, log, scale
from .tracking import by_pname, extra_attrs, extra_lists

# The page's palettes (page/palette.js PALETTES), for page.theme.
THEMES = ("classic", "catppuccin")


def page_settings(lists):
    """Return what the lists set for the page, for the data.

    Returns:
        {"theme": ...}, with only known values (problems reports the
        others).
    """
    theme = (lists.get("page") or {}).get("theme")
    return {"theme": theme} if theme in THEMES else {}


def problems(lists, nixpkgs, tracked, listed=None):
    """Return what's wrong with the lists, as sentences.

    Args:
        lists: The package lists.
        nixpkgs: The package index, by attribute.
        tracked: The rows' names.
        listed: How many of them the lists track (all of them unless every
            package is tracked): what the lists' size is checked against.
    """
    found = []
    handles = {
        (m.get("github") or "").lower()
        for p in nixpkgs.values()
        for m in p["meta"].get("maintainers") or []
        if isinstance(m, dict)
    }
    for handle in lists.get("maintainers") or []:
        if handle.lower() not in handles:
            found.append(
                f"maintainers: no package in nixos-unstable lists {handle} as a "
                "maintainer (a typo?)"
            )
    pnames = by_pname(nixpkgs)
    # The sets the package index has (python314Packages, haskellPackages):
    # a name in another one is most often in an alias of a set
    # (python3Packages), which the index doesn't have.
    sets = {attr.rpartition(".")[0] for attr in nixpkgs if "." in attr}
    for list_name, entries in extra_lists(lists).items():
        for name in entries:
            if not extra_attrs(name, nixpkgs, pnames):
                in_set = name.rpartition(".")[0]
                why = (
                    "a set's package needs the versioned set, like python314Packages"
                    if in_set and in_set not in sets
                    else "removed or renamed?"
                )
                found.append(
                    f"extraPackages.{list_name}: {name} isn't in nixpkgs ({why})"
                )
    for what, entries in (
        ("updateChecks", lists.get("updateChecks") or {}),
        ("ignoredUpdates", lists.get("ignoredUpdates") or {}),
        ("upToDate", lists.get("upToDate") or {}),
    ):
        for name in sorted(set(entries) - set(tracked)):
            found.append(f"{what}: {name} isn't a tracked package")
    found += follows_problems(lists.get("updateChecks") or {}, tracked)
    big = scale.problem(len(tracked) if listed is None else listed, lists)
    if big:
        found.append(big)
    most = lists.get("maxPackages")
    if most is not None and scale.limit(lists) != most:
        found.append(
            f"maxPackages: {most!r} isn't a positive whole number (using "
            f"{scale.MAX_PACKAGES:,})"
        )
    worked_out = lists.get("workedOutChecks")
    if worked_out is not None and not isinstance(worked_out, bool):
        found.append(
            f"workedOutChecks: {worked_out!r} isn't true or false (using true)"
        )
    theme = (lists.get("page") or {}).get("theme")
    if theme is not None and theme not in THEMES:
        found.append(
            f"page.theme: {theme} isn't one of the page's themes ({', '.join(THEMES)})"
        )
    return found


def follows_problems(checks, tracked):
    """Return the update checks whose follows can't work, as sentences.

    That's a check that follows (follows.py) a package that isn't tracked
    (where its versions and PRs would come from), itself, or a package that
    follows another (there are no chains).
    """
    found = []
    for name, target in sorted(follows.of(checks).items()):
        if name not in tracked:
            continue  # said above: the rule is for an untracked package
        if target == name:
            found.append(f"updateChecks.{name}: follows itself")
        elif target not in tracked:
            found.append(
                f"updateChecks.{name}: follows {target}, which isn't tracked "
                "(track it too: its versions and PRs are where this one's come from)"
            )
        elif target in follows.of(checks):
            found.append(
                f"updateChecks.{name}: follows {target}, which follows another "
                "package itself (follow that one instead)"
            )
    return found


def report(found):
    """Say each problem in the log as a warning (log.warn)."""
    for problem in found:
        log.warn(f"package lists: {problem}")
