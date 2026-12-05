"""Work out update checks from nixpkgs itself.

A package fetched from a GitHub tag (fetchFromGitHub, a release download)
is checked against that repository's tags, with the tag scheme its own tag
shows ("v" + version, ...); one fetched from a tag on a GitLab instance
(GITLAB_HOSTS) or on Codeberg (FORGEJO_HOSTS) the same way, against its
repository's tags there. One fetched from a commit is checked too when its
version is a release's (2.0, not 0-unstable-2024-05-01), against the tags
"v" + version or the version alone. These checks run with the other update checks
(upstream.py), for packages without a rule of their own or the
community's (which win), unless the lists turn them off
(`workedOutChecks = false;`). Each daily sync also logs how they compare
with Repology, and with the packages' rules.

A package fetched from a GitHub commit with an unstable version
(0-unstable-2024-05-01) has no version to compare; pin_check says what to
compare it with instead: its commit against the default branch, and the
repository's release tags against the release its version starts with.
"""

import collections
import re

from . import config, log
from .sources import github, upstream
from .sources import nixpkgs as nixpkgs_source
from .versions import is_newer

# The GitLab instances nixpkgs fetches from (fetchFromGitLab's domains), and
# the Forgejo ones (fetchFromGitea's, fetchFromCodeberg's): checked through
# each forge's API, without a token (sources/upstream.py's check_forge_tags).
GITLAB_HOSTS = (
    "gitlab.com",
    "gitlab.freedesktop.org",
    "gitlab.gnome.org",
    "invent.kde.org",
    "salsa.debian.org",
)
FORGEJO_HOSTS = ("codeberg.org",)
# A forge repository's URL: its host and path (GitLab's may be nested in
# groups: cubocore/coreapps/coreaction).
FORGE = re.compile(r"^https://([^/]+)/(.+?)(?:\.git)?/?$")
# A GitHub repository's URL: its owner and name.
GITHUB = re.compile(r"^https://github\.com/([^/]+)/([^/]+?)(?:\.git)?(?:/|$)")
# A full commit hash.
COMMIT = re.compile(r"^[0-9a-f]{40}$")
# A release download's tag, in its URL.
RELEASE = re.compile(r"/releases/download/([^/]+)/")
# A source archive's tag, in its URL.
ARCHIVE = re.compile(r"/archive/(?:refs/tags/)?(.+?)\.(?:tar\.gz|zip)$")
# Versions made of numbers only (1.19.28, 2024.05, 7_2): the tags a check
# worked out this way looks for. Others (betas, unstable versions) are left
# to Repology for now.
PLAIN = re.compile(r"[0-9]+(?:[._-][0-9]+)*")
# A date as a version (2020-01-23, 2021.09.08): a snapshot's, not a release's.
DATE = re.compile(r"(?:19|20)[0-9]{2}[._-][0-9]{2}[._-][0-9]{2}")
# An unstable version: the release it starts from, if any (0 for none), and
# its commit's date (0-unstable-2024-05-01, 1.2.12-unstable-2026-07-05,
# unstable-2020-01-23).
UNSTABLE = re.compile(r"^(?:(.+)-)?unstable-((?:19|20)[0-9]{2}-[0-9]{2}-[0-9]{2})$")
# The release tags looked for when an unstable version names no release:
# "v" or no prefix, numbers with dots.
ANY_RELEASE = r"^(?:v)?([0-9]+(?:[.][0-9]+)+)$"
# A versioned attribute, kept for one series of its program: its name ends in
# that series' numbers (tracy_0_11, gcc13, python313).
SUFFIX = re.compile(r"(?<![0-9])([0-9]+(?:_[0-9]+)*)$")


def series(attr, version):
    """Return the series a versioned attribute keeps, or None.

    The series is the start of its version: the digits the attribute's
    name ends in are the version's first parts, with underscores between
    them or run together, short of the whole version. tracy_0_11 with
    0.11.1 keeps "0.11"; python313 with 3.13.7 keeps "3.13".
    """
    m = SUFFIX.search(attr or "")
    if not m:
        return None
    parts = re.split(r"[._-]", version)
    for k in range(1, len(parts)):
        if m.group(1) in ("_".join(parts[:k]), "".join(parts[:k])):
            # The version's text up to the end of its k-th part (separators
            # are one character each).
            return version[: sum(map(len, parts[:k])) + k - 1]
    return None


def tag_of(src):
    """Return the tag (or commit) src was fetched from, or None."""
    if src.get("tag"):
        return src["tag"]
    rev = src.get("rev") or ""
    if rev.startswith("refs/tags/"):
        return rev.removeprefix("refs/tags/")
    url = src.get("url") or ""
    if m := RELEASE.search(url) or ARCHIVE.search(url):
        return m.group(1)
    return rev or None


def forge_check(src, attr=None):
    """Work out the tags check src's package would have, on its forge.

    A GitHub source gets github_check's; one from a GitLab instance or
    Codeberg the same tags pattern, against its repository there.

    Args:
        src: The package's source, as nixpkgs evaluates it.
        attr: The package's attribute.

    Returns:
        (check, None), the check as an update check ({"github", "tags"},
        {"gitlab": "host/path", "tags"} or {"forgejo": "host/owner/repo",
        "tags"}); or (None, why not).
    """
    m = FORGE.match(src.get("gitRepoUrl") or "")
    host = m and m.group(1).lower()
    if not m or host not in GITLAB_HOSTS + FORGEJO_HOSTS:
        check, why = github_check(src, attr)
        return check, (
            "not from GitHub, GitLab or Codeberg" if why == "not from GitHub" else why
        )
    pattern, why = tags_pattern(src, attr)
    if not pattern:
        return None, why
    kind = "gitlab" if host in GITLAB_HOSTS else "forgejo"
    return {kind: f"{host}/{m.group(2)}", "tags": pattern, **separator(src)}, None


def forge_of(check):
    """Return a worked-out check's forge, as the log names it, and its repository."""
    if "github" in check:
        return "GitHub", check["github"]
    if "gitlab" in check:
        host = check["gitlab"].split("/")[0]
        return ("GitLab" if host == "gitlab.com" else host), check["gitlab"]
    host = check["forgejo"].split("/")[0]
    return ("Codeberg" if host == "codeberg.org" else host), check["forgejo"]


def github_check(src, attr=None):
    """Work out the GitHub tags check src's package would have.

    Its tags pattern is tags_pattern's.

    Args:
        src: The package's source, as nixpkgs evaluates it.
        attr: The package's attribute.

    Returns:
        (check, None), the check as an update check ({"github", "tags"});
        or (None, why not).
    """
    m = GITHUB.match(src.get("gitRepoUrl") or "") or GITHUB.match(src.get("url") or "")
    if not m:
        return None, "not from GitHub"
    pattern, why = tags_pattern(src, attr)
    if not pattern:
        return None, why
    return {
        "github": f"{m.group(1)}/{m.group(2)}",
        "tags": pattern,
        **separator(src),
    }, None


def tag_form(version, tag):
    """Return how a tag writes a version.

    Most tags end with the version as nixpkgs writes it (v1.2.3). Some
    write it with another separator between its numbers (R_2_11_0,
    rel-7-46-0 for 2.11.0 and 7.46.0).

    Args:
        version: nixpkgs' version, a plain one.
        tag: The tag.

    Returns:
        (the tag's prefix, the separator it writes instead of the
        version's, or None when it writes the version as it is); or None
        when the tag doesn't end with the version either way.
    """
    if tag.endswith(version):
        return tag.removesuffix(version), None
    seps = set(re.sub("[0-9]", "", version))
    if len(seps) != 1:
        return None
    (sep,) = seps
    for other in "._-":
        written = version.replace(sep, other)
        if other != sep and tag.endswith(written):
            prefix = tag.removesuffix(written)
            # Not inside a longer number (11_2_0 isn't 1_2_0's).
            if not prefix[-1:].isdigit():
                return prefix, other
    return None


def separator(src):
    """Return the separator a check's tags write, when it isn't the version's.

    Args:
        src: The package's source, as nixpkgs evaluates it.

    Returns:
        {"separator": {"tag": "_", "version": "."}}, or {} when the tags
        write the version as nixpkgs does.
    """
    version, tag = src.get("version") or "", tag_of(src) or ""
    form = None if COMMIT.match(tag) else tag_form(version, tag)
    if not form or not form[1]:
        return {}
    (sep,) = set(re.sub("[0-9]", "", version))
    return {"separator": {"tag": form[1], "version": sep}}


def tags_pattern(src, attr=None):
    """Work out the pattern src's repository's tags would match.

    The tags it takes look like nixpkgs' version: the same prefix and
    separators, and, for a version with separators (1.2.3), at least one
    (not 20240214, a date). For a versioned attribute (series), only that
    series' tags count. A source fetched from a commit has no tag to show
    the prefix: "v" or none, when its version is a release's (released).

    Args:
        src: The package's source, as nixpkgs evaluates it.
        attr: The package's attribute.

    Returns:
        (pattern, None), its capture group the version; or (None, why not).
    """
    version, tag = src.get("version") or "", tag_of(src)
    if not tag:
        return None, "no tag"
    commit = bool(COMMIT.match(tag))
    if commit and not (PLAIN.fullmatch(version) and released(version)):
        return None, "a commit (unstable version)"
    if not PLAIN.fullmatch(version):
        return None, "not a plain version"
    form = None if commit else tag_form(version, tag)
    if not commit and form is None:
        return None, "tag doesn't end with the version"
    # The separators the version uses (dots, as a rule), so 1.2.3 doesn't
    # match 1_2_3-style tags of another scheme; or the one the tag writes
    # instead (R_2_11_0 for 2.11.0: the check's "separator").
    seps = "".join(sorted(set(re.sub("[0-9]", "", version))))
    other = form[1] if form else None
    if not seps:  # a single number (4065): a single number, or more parts
        number = r"[0-9]+(?:[.][0-9]+)*"
    elif kept := series(attr, version):
        if other:
            kept = kept.replace(seps, other)
        number = f"{re.escape(kept)}(?:[{re.escape(other or seps)}][0-9]+)+"
    else:
        number = f"[0-9]+(?:[{re.escape(other or seps)}][0-9]+)+"
    # A commit has no tag to take the prefix from: "v" or none, the most
    # common schemes.
    prefix = "(?:v)?" if commit else re.escape(form[0])
    return f"^{prefix}({number})$", None


def released(version):
    """Tell whether a version fetched from a commit looks like a release's.

    A release's has separators (2.0, 1.8.1), and isn't a date (2020-01-23,
    2021.09.08) or a single number (20180405), which are a snapshot's.

    Args:
        version: nixpkgs' version, a plain one.

    Returns:
        True when its tags can be looked for.
    """
    if not re.search(r"[._-]", version):
        return False
    return not DATE.fullmatch(version)


def pin_check(src, attr=None):
    """Work out what src's package, pinned to a GitHub commit, is compared with.

    Its version is an unstable one (UNSTABLE). Its release tags are looked
    for with the pattern tags_pattern gives the release its version starts
    with (1.2.12 in 1.2.12-unstable-2026-07-05), or ANY_RELEASE when it
    names none (0-unstable-...).

    Args:
        src: The package's source, as nixpkgs evaluates it.
        attr: The package's attribute.

    Returns:
        (check, None), the check as {"github", "commit", "date", "tags",
        "release"?} ("release": the release its version starts with); or
        (None, why not).
    """
    m = GITHUB.match(src.get("gitRepoUrl") or "")
    if not m:
        return None, "not from GitHub"
    rev = src.get("rev") or ""
    if not COMMIT.match(rev):
        return None, "not a commit"
    unstable = UNSTABLE.match(src.get("version") or "")
    if not unstable:
        return None, "not an unstable version"
    start, date = unstable.groups()
    release = start if start and PLAIN.fullmatch(start) and released(start) else None
    pattern = None
    if release:
        pattern, _ = tags_pattern({"version": release, "rev": rev}, attr)
    check = {
        "github": f"{m.group(1)}/{m.group(2)}",
        "commit": rev,
        "date": date,
        "tags": pattern or ANY_RELEASE,
    }
    return {**check, **({"release": release} if release else {})}, None


def for_row(row, sources):
    """Work out a row's check from the first of its attributes that gives one.

    Returns:
        (check, None), or (None, why not) from the first attribute that has
        a source.
    """
    why = "no source"
    for attr in row.get("attrs") or [row["name"]]:
        if attr not in sources:
            continue
        check, reason = forge_check(sources[attr], attr)
        if check:
            return check, None
        if why == "no source":
            why = reason
    return None, why


def verdict(row, version, rule, forge="GitHub"):
    """Compare a worked-out check's version with what the sync has.

    It's compared with Repology, or, when the row has an update check of
    its own (rule), with that rule's result. Where those differ, the rule
    is what the row uses (a series the worked-out check can't tell, for
    example), so that's no disagreement.

    Args:
        row: The row.
        version: The worked-out check's version.
        rule: Whether the row has an update check of its own.
        forge: Where the check read it, for what to say (forge_of).

    Returns:
        ("agree", "disagree" or "rule differs", what to say).
    """
    nix = row.get("nixVersion")
    if rule:
        theirs = (row.get("upstream") or {}).get("version")
        if theirs is None or theirs == version:
            return "agree", f"{version}, as its rule"
        return "rule differs", f"{version}, its rule {theirs}"
    by_github = is_newer(version, nix)
    by_repology = row.get("nixStatus") in config.OUTDATED_STATUSES
    ref = row.get("refVersion")
    if not by_github and not by_repology:
        return "agree", "up to date"
    if by_github and by_repology:
        if ref == version:
            return "agree", f"outdated, {version}"
        return "disagree", f"both outdated: {forge} {version}, Repology {ref}"
    if by_github:
        return "disagree", f"{forge} {version}, Repology up to date"
    return "disagree", f"Repology {ref}, {forge} {version}"


def enabled(lists):
    """Return whether the lists use worked-out checks.

    They do unless they turn them off with `workedOutChecks = false;`.
    """
    return (lists or {}).get("workedOutChecks") is not False


class WorkedOut:
    """The checks worked out for a sync's rows.

    Attributes:
        checks: {name: check}.
        not_worked: Why the rest have none, as a Counter.
        repology: Each row's newest version by Repology before the update
            checks change it ({name: refVersion}), to compare with.
    """

    def __init__(self, checks, not_worked, repology):
        """Hold the checks, the reasons for the rest, and Repology's versions."""
        self.checks, self.not_worked, self.repology = checks, not_worked, repology

    def to_run(self, rules):
        """Return the worked-out checks of packages without a rule."""
        return {n: c for n, c in self.checks.items() if n not in rules}


def work_out(lists, rows, rules, revision, evaluations=None):
    """Work out the update checks for rows.

    Args:
        lists: The package lists.
        rows: The rows.
        rules: The update checks the lists and the community give.
        revision: The nixpkgs revision to evaluate the sources at.
        evaluations: The sync's nixpkgs.Evaluations, or None.

    Returns:
        A WorkedOut, or None when the checks are turned off, or (with the
        reason in the log) there's no GitHub token to run them with, or
        nixpkgs didn't evaluate.
    """
    if not enabled(lists):
        return None
    if not github.token():
        log.info("Worked-out update checks: skipped (no GITHUB_TOKEN)")
        return None
    rows = [row for row in rows if row.get("nixVersion")]
    try:
        attrs = {a for row in rows for a in row.get("attrs") or [row["name"]]}
        sources = nixpkgs_source.sources(attrs, revision, evaluations)
    except nixpkgs_source.EvalError as e:
        log.info(f"Worked-out update checks: skipped ({e})")
        return None
    checks, not_worked = {}, collections.Counter()
    for row in rows:
        if "follows" in rules.get(row["name"], {}):
            continue
        check, why = for_row(row, sources)
        if check:
            checks[row["name"]] = check
        else:
            not_worked[why] += 1
    repology = {row["name"]: row.get("refVersion") for row in rows}
    return WorkedOut(checks, not_worked, repology)


def report(worked, rows, rules, failed):
    """Log how the worked-out checks compare, in a log group of the sync's output.

    The checks that ran are read from their rows (after
    upstream.add_checks) and compared with Repology. Those of packages with
    a rule are run here, only for this, and compared with the rule's
    result.

    Args:
        worked: work_out's result.
        rows: The rows.
        rules: The update checks the lists and the community give.
        failed: add_checks' {name: why} for the worked-out checks that
            couldn't run.
    """
    by_name = {row["name"]: row for row in rows}
    failed, found = dict(failed), {}
    for name in worked.to_run(rules):
        up = by_name[name].get("upstream") or {}
        if up.get("inferred"):
            found[name] = up["version"]

    def keep_previous(name, why):
        """Note that name's check couldn't run."""
        failed[name] = why

    def add(name, version, where, what, **_):
        """Note a check's version for name, or that nothing matched in where."""
        if version is None:
            failed[name] = f"nothing in {where} matches {what}"
        else:
            found[name] = version

    ruled = {n: c for n, c in worked.checks.items() if n in rules}
    if on_github := {n: c for n, c in ruled.items() if "github" in c}:
        # The same requests as the tags checks: GITHUB_REPOS_BATCH
        # repositories each.
        upstream.check_tags(github.token(), on_github, keep_previous, add)
    if elsewhere := {n: c for n, c in ruled.items() if "github" not in c}:
        upstream.check_forge_tags(elsewhere, keep_previous, add)
    lines = collections.defaultdict(list)
    for name in sorted(found):
        # Repology's view as it was before the update checks.
        row = {**by_name[name], "refVersion": worked.repology.get(name)}
        forge, repo = forge_of(worked.checks[name])
        kind, what = verdict(row, found[name], name in rules, forge)
        lines[kind].append(f"  {name} {row['nixVersion']}: {what}  ({repo})")
    agree, disagree = len(lines["agree"]), len(lines["disagree"])
    differ = len(lines["rule differs"])
    used = len(worked.to_run(rules))
    title = (
        f"Worked-out update checks: {len(worked.checks)} of "
        f"{len(worked.repology)} packages ({used} used, {len(ruled)} with a "
        f"rule), {agree} agree with Repology or their rule, {disagree} don't, "
        f"{differ} differ from their rule (the rule is used), {len(failed)} failed"
    )
    with log.group(title):
        log.info(
            "Not worked out: "
            + ", ".join(f"{n} {why}" for why, n in worked.not_worked.most_common())
        )
        for heading, kind in (
            ("Disagree", "disagree"),
            ("Rule differs (the rule is used)", "rule differs"),
            ("Agree", "agree"),
        ):
            log.info("\n".join([f"{heading}:", *lines[kind]]))
        log.info("Failed (left to Repology):")
        for name in sorted(failed):
            log.info(f"  {name}: {failed[name]}")
