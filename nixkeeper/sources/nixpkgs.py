"""Read what nixpkgs itself says.

That's the package lists (Nix files), the channel's package index and
revision, where nixpkgs marks packages broken, where their sources come
from, and their patches.
"""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request

import brotli

from .. import config, log
from ..errors import Problem


def read_lists(path=None):
    """Read the package lists.

    They're read from a JSON file as it is, or from the Nix folder
    (package-lists/) by evaluating it.

    Returns:
        {"maintainers": [...], "extraPackages": [...], "updateChecks":
        {...}, "ignoredUpdates": {...}, "upToDate": {...}, ...}.

    Raises:
        Problem: There are no lists at path, nix isn't on the PATH, or
            the lists don't evaluate.
    """
    path = path or config.LISTS
    if not os.path.exists(path):
        raise Problem(
            f"No package lists at {path}. Start some with `nixkeeper init "
            "--maintainer <your GitHub handle>`, or point --lists (or "
            "NIXKEEPER_LISTS) at yours."
        )
    if path.endswith(".json"):
        with open(path) as f:
            return json.load(f)
    try:
        result = subprocess.run(
            [
                "nix",
                "eval",
                "--extra-experimental-features",
                "nix-command flakes",
                "--json",
                "-f",
                path,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError:
        raise Problem(
            "nixkeeper needs nix on the PATH to read the package lists (or give "
            "it a JSON file of them with --lists)."
        ) from None
    except subprocess.CalledProcessError as e:
        raise Problem(
            f"The package lists at {path} didn't evaluate:\n{e.stderr.strip()}"
        ) from None
    return json.loads(result.stdout)


def channel_revision():
    """Return the nixpkgs commit the channel, and so the index, was built from.

    When it can't be fetched, that's the branch name instead: links then
    still work, though their line numbers may have drifted.
    """
    req = urllib.request.Request(
        config.NIXPKGS_REVISION_URL, headers={"User-Agent": config.user_agent()}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            revision = resp.read().decode().strip()
    except (urllib.error.URLError, OSError) as e:
        log.info(f"  couldn't fetch the channel revision ({e})")
        return config.NIXPKGS_BRANCH
    return revision or config.NIXPKGS_BRANCH


# meta.broken of each attribute (null if it doesn't evaluate), on the
# platform of the legacyPackages it's applied to.
# The attributes nixpkgs marks broken, of those asked: only those, so every
# package's answer for a commit is a few thousand names, not 128,000 answers
# (an attribute that doesn't evaluate isn't one).
BROKEN_EXPR = """pkgs: builtins.filter (attr:
  let
    pkg = pkgs.lib.attrByPath (pkgs.lib.splitString "." attr) { } pkgs;
    r = builtins.tryEval (pkg.meta.broken or false);
  in r.success && r.value == true) {attrs}"""


EVALUATIONS = "evaluations.json"


class Evaluations:
    """evaluate's answers kept between syncs (EVALUATIONS), and those this run used.

    The channel moves once or twice a day, so a sync every few hours would
    otherwise fetch and evaluate the same commit again for the same answers.
    The sync makes one (read) and writes what it used for the next (used).
    Hydra's thread and the main thread both ask, so it holds a lock.
    """

    def __init__(self, answers=None):
        """Hold answers: {"<revision> <system> <expression's hash>": {attr: answer}}."""
        self.answers = answers or {}
        self.asked = set()  # the keys asked this run
        self.lock = threading.Lock()

    @classmethod
    def read(cls, out_dir=None):
        """Read the answers the last sync wrote, as EVALUATIONS in out_dir.

        Returns:
            An Evaluations, with none when there's no file or it can't be
            read.
        """
        found = {}
        try:
            with open(os.path.join(config.data_dir(out_dir), EVALUATIONS)) as f:
                found = json.load(f).get("answers") or {}
        except (OSError, ValueError, AttributeError):
            pass
        return cls(found)

    def count(self):
        """Return how many answers there are."""
        with self.lock:
            return sum(len(v) for v in self.answers.values())

    def get(self, key, attrs):
        """Note key as asked, and return its known answers and the attrs it lacks.

        Returns:
            (known, missing): {attr: answer} for key, and the attrs (each
            once) not in it.
        """
        with self.lock:
            self.asked.add(key)
            known = dict(self.answers.setdefault(key, {}))
        return known, [a for a in dict.fromkeys(attrs) if a not in known]

    def add(self, key, answers):
        """Keep answers ({attr: answer}) for key."""
        with self.lock:
            self.answers.setdefault(key, {}).update(answers)

    def used(self):
        """Return the answers this run asked for, to write as EVALUATIONS.

        Those of commits no longer asked about are dropped.

        Returns:
            {"answers": ...}.
        """
        with self.lock:
            return {
                "answers": {
                    key: self.answers[key]
                    for key in sorted(self.asked)
                    if key in self.answers
                }
            }


def evaluate(revision, system, expr, attrs, evaluations=None):
    """Evaluate expr at the channel's revision for system.

    expr is a function of legacyPackages, with {attrs} where the list of
    attributes goes. The attributes are read from a file, not put on nix's
    command line: Linux limits one argument to 128 KB, a few thousand
    attribute names (reading a file outside the store takes --impure;
    what's evaluated is still that revision).

    Args:
        revision: The commit, or a branch's name.
        system: The system to evaluate for.
        expr: The expression.
        attrs: The attributes.
        evaluations: The sync's Evaluations, or None to keep nothing. With
            them, only the attributes not answered at that revision yet are
            evaluated: none, most syncs between channel moves. Not for a
            branch name, which moves.

    Returns:
        The JSON answer, one value per attribute.

    Raises:
        EvalError: nix failed; its last line of output says why.
    """
    if evaluations is None or revision == config.NIXPKGS_BRANCH:
        return _evaluate(revision, system, expr, attrs)
    key = f"{revision} {system} {hashlib.sha256(expr.encode()).hexdigest()[:12]}"
    known, missing = evaluations.get(key, attrs)
    if missing:
        values = _evaluate(revision, system, expr, missing)
        found = dict(zip(missing, values, strict=True))
        evaluations.add(key, found)
        known.update(found)
    return [known[a] for a in attrs]


def _evaluate(revision, system, expr, attrs):
    """Ask nix itself for evaluate's answer."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "attrs.json")
        with open(path, "w") as f:
            json.dump(attrs, f)
        listed = f"(builtins.fromJSON (builtins.readFile {json.dumps(path)}))"
        return _nix_eval(revision, system, expr.replace("{attrs}", listed))


# How long one evaluation may take, in seconds: every package's meta.broken
# for a system takes about 20 s (2026-12-11), so this is only for one that
# hangs, which would otherwise hold the whole sync.
EVAL_TIMEOUT = 20 * 60
# Environment variables an evaluation doesn't get: nixpkgs' code runs with
# --impure, where builtins.getEnv reads any (the sync's GITHUB_TOKEN). nix's
# own access to GitHub doesn't go through them.
SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|KEY$", re.IGNORECASE)


def eval_environment(environ=None):
    """Return the environment an evaluation runs in.

    Args:
        environ: The environment to start from (os.environ by default).

    Returns:
        environ without the variables SECRET_NAME matches.
    """
    environ = os.environ if environ is None else environ
    return {k: v for k, v in environ.items() if not SECRET_NAME.search(k)}


def _nix_eval(revision, system, apply):
    """Evaluate legacyPackages.system at revision, with apply applied.

    It runs without the sync's secrets (eval_environment), for at most
    EVAL_TIMEOUT.

    Returns:
        The JSON answer.

    Raises:
        EvalError: nix failed, its last line of output saying why, or took
            longer than EVAL_TIMEOUT.
    """
    try:
        out = subprocess.run(
            [
                "nix",
                "eval",
                "--extra-experimental-features",
                "nix-command flakes",
                "--impure",
                "--json",
                f"github:NixOS/nixpkgs/{revision}#legacyPackages.{system}",
                "--apply",
                apply,
            ],
            capture_output=True,
            text=True,
            check=True,
            env=eval_environment(),
            timeout=EVAL_TIMEOUT,
        )
        return json.loads(out.stdout)
    except subprocess.TimeoutExpired as e:
        raise EvalError(f"took over {EVAL_TIMEOUT // 60} minutes") from e
    except (subprocess.CalledProcessError, OSError, ValueError) as e:
        # nix's last line of output says what went wrong.
        lines = (getattr(e, "stderr", None) or "").strip().splitlines()
        raise EvalError(lines[-1] if lines else str(e)) from e


class EvalError(Exception):
    """Raised when nixpkgs doesn't evaluate (evaluate), with nix's reason."""


def broken(attrs, revision, evaluations=None):
    """Find where nixpkgs marks each attribute broken, at the channel's revision.

    The index can't say: it's evaluated for x86_64-linux only, and `broken =
    stdenv.hostPlatform.isDarwin;` is false there. So nixpkgs is evaluated
    per platform instead (evaluation only, so darwin works from Linux): for
    every package, about 20 s and 2 GB a platform (2026-12-11). With the
    sync's evaluations (Evaluations), each platform's answer is kept for the
    commit and these attributes: evaluated again when the channel moves or
    the attributes change.

    Returns:
        ({attr: [the systems where nixpkgs marks it broken]}, {the systems
        evaluated}). A system that fails is left out of both, with a
        warning: it's extra information, not worth failing the sync, and the
        others still say theirs.
    """
    attrs = sorted(set(attrs))
    listed = hashlib.sha256("\n".join(attrs).encode()).hexdigest()[:12]
    expr = hashlib.sha256(BROKEN_EXPR.encode()).hexdigest()[:12]
    result = {}
    evaluated = set()
    for system in config.HYDRA_SYSTEMS:
        key = f"{revision} {system} {expr} {listed}"
        try:
            if evaluations is None or revision == config.NIXPKGS_BRANCH:
                found = _evaluate(revision, system, BROKEN_EXPR, attrs)
            else:
                known, missing = evaluations.get(key, ["broken"])
                if missing:
                    known = {"broken": _evaluate(revision, system, BROKEN_EXPR, attrs)}
                    evaluations.add(key, known)
                found = known["broken"]
        except EvalError as e:
            log.warn(f"Couldn't evaluate meta.broken on {system}: {e}")
            continue
        evaluated.add(system)
        for attr in found:
            result.setdefault(attr, []).append(system)
    return result, evaluated


# Where each attribute's source comes from: its version, and its src's
# repository (fetchFromGitHub and the like), tag, rev and first URL; null for
# a field it doesn't have, and for an attribute that doesn't evaluate.
SOURCES_EXPR = """pkgs: map (attr:
  let
    lib = pkgs.lib;
    pkg = lib.attrByPath (lib.splitString "." attr) { } pkgs;
    text = s: f: let r = builtins.tryEval (s.${f} or null);
      in if r.success && builtins.isString r.value then r.value else null;
    srcTry = builtins.tryEval (pkg.src or null);
    src = if srcTry.success && builtins.isAttrs srcTry.value then srcTry.value else { };
    urls = builtins.tryEval (src.urls or [ ]);
    found = {
      version = text pkg "version";
      gitRepoUrl = text src "gitRepoUrl";
      tag = text src "tag";
      rev = text src "rev";
      url = if urls.success && builtins.isList urls.value && urls.value != [ ]
        then builtins.head urls.value else text src "url";
    };
    r = builtins.tryEval (builtins.deepSeq found found);
  in if r.success then r.value else null) {attrs}"""


def sources(attrs, revision, evaluations=None):
    """Read where each attribute's source comes from, at the channel's revision.

    That's for x86_64-linux: where sources come from doesn't depend on the
    platform, as a rule. With the sync's evaluations (Evaluations), answers
    are reused.

    Returns:
        {attr: {"version", "gitRepoUrl", "tag", "rev", "url"}}; attributes
        that don't evaluate are left out.

    Raises:
        EvalError: nixpkgs doesn't evaluate.
    """
    attrs = sorted(attrs)
    values = evaluate(revision, "x86_64-linux", SOURCES_EXPR, attrs, evaluations)
    return {a: v for a, v in zip(attrs, values, strict=True) if v}


# Each attribute's patches, as text a CVE id can be found in: a patch
# file's name, a fetched patch's name and URLs; null for an attribute that
# doesn't evaluate. nixpkgs names a CVE's fix after it more often than not
# (CVE-2026-56391.patch, a fetchpatch of upstream's commit).
PATCHES_EXPR = """pkgs: map (attr:
  let
    lib = pkgs.lib;
    pkg = lib.attrByPath (lib.splitString "." attr) { } pkgs;
    listed = builtins.tryEval (pkg.patches or [ ]);
    patches =
      if listed.success && builtins.isList listed.value then listed.value else [ ];
    urls = p:
      let u = builtins.tryEval (p.urls or (lib.optional (p ? url) p.url));
      in if u.success && builtins.isList u.value
        then lib.filter builtins.isString u.value else [ ];
    names = p:
      let
        r = builtins.tryEval (
          if builtins.isPath p || builtins.isString p
          then [ (baseNameOf (toString p)) ]
          else if builtins.isAttrs p
          then lib.optional (p ? name && builtins.isString p.name) p.name ++ urls p
          else [ ]
        );
      in if r.success then r.value else [ ];
    found = lib.concatMap names patches;
    r = builtins.tryEval (builtins.deepSeq found found);
  in if r.success then r.value else null) {attrs}"""


def patches(attrs, revision, evaluations=None):
    """Read each attribute's patches at revision, for x86_64-linux.

    With the sync's evaluations (Evaluations), answers are reused.

    Returns:
        {attr: [patch names and URLs]}, for the attrs that have any.

    Raises:
        EvalError: nixpkgs doesn't evaluate.
    """
    attrs = sorted(attrs)
    if not attrs:
        return {}
    values = evaluate(revision, "x86_64-linux", PATCHES_EXPR, attrs, evaluations)
    return {a: v for a, v in zip(attrs, values, strict=True) if v}


def load_index(url=None):
    """Download a channel's package index: nixos-unstable's, or the one at url.

    Returns:
        {attribute: package (pname, version, meta)}.
    """
    log.info("Downloading nixpkgs package index...")
    req = urllib.request.Request(
        url or config.NIXPKGS_INDEX_URL, headers={"User-Agent": config.user_agent()}
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        # Includes nested sets (haskellPackages.foo), but not aliases such as
        # python3Packages: those need their versioned name (python313Packages).
        return json.loads(brotli.decompress(resp.read()))["packages"]


# The systems nixpkgs builds for (Hydra), by family: what a row's platforms
# say it's available on, and the page's per-system filter.
SYSTEMS = {
    "linux": ("x86_64-linux", "aarch64-linux"),
    "darwin": ("aarch64-darwin",),
}


def platforms(pkgs):
    """Work out where any of pkgs is available.

    That's from meta.platforms less meta.badPlatforms: Linux and Darwin
    (any system of each), and "systems" (of SYSTEMS) when those don't
    already say which, such as a package on x86_64-linux but not
    aarch64-linux (about 1,900 attributes of 151,000 on 2026-10-07).

    Returns:
        {"linux", "darwin", "systems"?}, or None when none of pkgs declares
        platforms: nixpkgs then doesn't restrict them.
    """

    def strings(field, p):
        """Return the strings in p's meta field."""
        return {s for s in p["meta"].get(field) or [] if isinstance(s, str)}

    declared = [p for p in pkgs if p["meta"].get("platforms")]
    if not declared:
        return None
    available = set().union(
        *(strings("platforms", p) - strings("badPlatforms", p) for p in declared)
    )
    found = {
        family: any(s.endswith(f"-{family}") for s in available) for family in SYSTEMS
    }
    # What the families imply, against what's there.
    implied = {s for family, ok in found.items() if ok for s in SYSTEMS[family]}
    known = {s for systems in SYSTEMS.values() for s in systems}
    if (available & known) != implied:
        found["systems"] = sorted(available & known)
    return found


def available_on(platforms, system):
    """Return whether a row is available on system, as the page's filter says.

    Args:
        platforms: The row's platforms (platforms()'s result).
        system: The system, such as x86_64-linux.
    """
    if platforms is None:
        return True
    if not platforms.get(system.rsplit("-", 1)[-1]):
        return False
    systems = platforms.get("systems")
    return systems is None or system in systems
