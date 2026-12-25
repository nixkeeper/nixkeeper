"""Why things fail, across packages (causes.py)."""

import unittest

from nixkeeper import causes


def failing(name, *lines, because="compile", set_=None):
    row = {
        "name": name,
        "builds": [
            {
                "attr": name,
                "system": "x86_64-linux",
                "status": "failed",
                "failedBecause": because,
                "failedExcerpt": list(lines),
            }
        ],
    }
    if set_:
        row["set"] = set_
    return row


class ErrorLine(unittest.TestCase):
    def test_the_specific_line_not_the_generic_one(self):
        self.assertEqual(
            causes.error_line(
                [
                    "foo.c:12:3: error: call to undeclared function 'bar'",
                    "collect2: error: ld returned 1 exit status",
                ]
            ),
            "foo.c:12:3: error: call to undeclared function 'bar'",
        )
        # Only generic lines: the cause isn't in the excerpt.
        self.assertEqual(causes.error_line(["make: *** [all] Error 2"]), "")

    def test_what_differs_taken_out(self):
        a = "/build/src/a.c:12:3: error: 'x' undeclared"
        b = "/build/other/b.c:99:1: error: 'y' undeclared"
        self.assertEqual(causes.signature(a), causes.signature(b))
        # A file with or without its directory: the same error.
        c = "c.c:5:2: error: 'z' undeclared"
        self.assertEqual(causes.signature(a), causes.signature(c))
        self.assertEqual(causes.signature(c), "<file>: error: '…' undeclared")
        # In a store path too.
        d = (
            "/nix/store/"
            + "a" * 32
            + "-absl-dev/include/x/y.h:502:24: error: 'q' undeclared"
        )
        self.assertEqual(causes.signature(d), "<store>/<file>: error: '…' undeclared")


class Groups(unittest.TestCase):
    def test_a_package_not_installed_is_not_a_wrong_pname(self):
        line = (
            "importlib.metadata.PackageNotFoundError: No package metadata was "
            "found for setuptools-scm"
        )
        self.assertEqual(causes.title_of(line), (None, None))

    def test_python_causes_named_whatever_the_package(self):
        """Excerpts from Hydra's logs (2026-12-24): one group each, though
        the lines name the package or its own version bounds."""
        for title, excerpts in (
            (
                "pname isn't the Python project's name",
                [
                    (
                        f"No package metadata was found for {name}",
                        "This usually means that the derivation's pname does not "
                        "correspond to the project name, as found on PyPI",
                    )
                    for name in ("pex-entysec", "glueviz", "aider-chat")
                ],
            ),
            (
                "Not ready for flit_core 4",
                [
                    ("\tflit_core<4,>=3.4", "\t\twanted: <4", "\t\tfound: 4.2.0"),
                    ("\tflit_scm -> flit-core~=3.5", "\t\tfound: 4.2.0"),
                    (
                        "flit_core.config.ConfigError: The [tool.flit.metadata] "
                        "table is no longer supported. Switch to [project]",
                    ),
                ],
            ),
        ):
            with self.subTest(title=title):
                rows = [failing(f"p{i}", *e) for i, e in enumerate(excerpts)]
                groups = causes.build_groups(rows)
                self.assertEqual(
                    [(g["title"], g["count"]) for g in groups], [(title, 3)]
                )

    def test_the_same_error_grouped_titled_the_biggest_first(self):
        rows = (
            [
                failing(
                    f"py{i}", "ModuleNotFoundError: No module named 'pkg_resources'"
                )
                for i in range(4)
            ]
            + [
                failing(f"c{i}", f"/build/x{i}.c:{i}:1: error: some odd thing '{i}'")
                for i in range(3)
            ]
            + [
                failing("lone", "/build/y.c:1:1: error: unique"),
                # In a set updated in bulk: counted on its set's line, not here.
                failing(
                    "set.a",
                    "ModuleNotFoundError: No module named 'pkg_resources'",
                    set_="rPackages",
                ),
            ]
        )
        groups = causes.build_groups(rows)
        self.assertEqual([g["count"] for g in groups], [4, 3])
        first, second = groups
        self.assertEqual(first["title"], "Python module missing: pkg_resources")
        self.assertEqual(first["about"], "python")
        self.assertEqual(len(first["key"]), 10)
        self.assertNotIn("title", second)  # no known pattern: its line
        self.assertEqual(second["signature"], "<file>: error: some odd thing '…'")

    def test_kernel_modules_under_the_kernels_title(self):
        # The kernel dropped a function or changed a callback: not C23, nor
        # the compiler, in a kernel module.
        implicit = "x.c:3:1: error: implicit declaration of function 'wmi_has_guid'"
        pointer = (
            "y.c:9:2: error: initialization of 'int (*)(struct usb_hcd *)' "
            "from incompatible pointer type"
        )
        rows = [
            failing(f"linuxKernel.packages.linux_6_{i}.drv{i}", implicit)
            for i in range(2)
        ] + [
            failing("linuxPackages.other", pointer),
            failing("a", implicit),
            failing("b", implicit),
            failing("c", implicit),
        ]
        groups = {g["title"]: g["count"] for g in causes.build_groups(rows)}
        self.assertEqual(
            groups,
            {
                "Kernel driver vs. a newer kernel's API": 3,
                "Implicit function declarations (C23 by default)": 3,
            },
        )

    def test_errors_in_a_dependencys_files_under_its_name(self):
        """A compiler's error in another package's headers is that package's
        change: grouped by its name, whatever the version or the error.
        Known causes keep their title; a package's own files don't count."""
        glibc = "/nix/store/{}-glibc-2.44-dev/include/{}.h:12:3: error: {}"
        h = "a" * 32
        rows = [
            failing("a", glibc.format(h, "stdio", "conflicting types for 'getline'")),
            failing("b", glibc.format(h, "unistd", "expected ')' before 'x'")),
            failing(
                "c", glibc.format(h, "string", "implicit declaration of function 'f'")
            ),
            # A Python package's own installed files: not a dependency.
            failing(
                "python313Packages.grain",
                f"/nix/store/{h}-python3.13-grain-0.2/lib/python3.13/site-packages/"
                "grain/x.py:1: error: bad",
            ),
        ]
        groups = {g.get("title"): g for g in causes.build_groups(rows)}
        self.assertEqual(groups["Errors in glibc's files"]["count"], 3)
        self.assertEqual(groups["Errors in glibc's files"]["about"], "dependency")
        self.assertIsNone(
            causes.dependency_of(rows[3]["builds"][0]["failedExcerpt"][0], rows[3])
        )
        # A Python package's dependency, by its name without the interpreter.
        self.assertEqual(
            causes.dependency_of(
                f"/nix/store/{h}-python3.14-rich-15.0.0/lib/python3.14/site-packages/x",
                rows[0],
            ),
            "rich",
        )
        # Its interpreter's prefix first: 3to2's, not python3.14's.
        self.assertEqual(causes.package_name("python3.14-3to2-1.1.1"), "3to2")
        # Its own by what it builds too: foo-1.0, for attribute foo_1.
        foo = failing(
            "foo_1", f"/nix/store/{h}-foo-1.0-dev/include/foo.h:1:1: error: x"
        )
        foo["builds"][0]["name"] = "foo-1.0"
        self.assertIsNone(
            causes.dependency_of(foo["builds"][0]["failedExcerpt"][0], foo)
        )
        self.assertEqual(
            causes.dependency_of(foo["builds"][0]["failedExcerpt"][0], rows[0]), "foo"
        )
        # A known cause keeps its title: a missing module, in a dependency's
        # files too.
        missing = (
            f"/nix/store/{h}-foo-1/lib/x.py: ModuleNotFoundError: No module named 'six'"
        )
        self.assertEqual(causes.title_of(missing)[0], "Python module missing: six")
        kernel = failing(
            "linuxPackages.drv",
            f"/nix/store/{h}-linux-6.18-dev/include/linux/x.h:3:1: error: "
            "implicit declaration of function 'wrmsrl'",
        )
        self.assertEqual(
            [g.get("title") for g in causes.build_groups([kernel] * 3)],
            ["Kernel driver vs. a newer kernel's API"],
        )
        # Any error of a kernel module's in the kernel's headers too.
        odd = failing(
            "linuxPackages.odd",
            f"/nix/store/{h}-linux-6.18-dev/include/linux/x.h:3:1: error: odd",
        )
        self.assertEqual(
            [g.get("title") for g in causes.build_groups([odd] * 3)],
            ["Kernel driver vs. a newer kernel's API"],
        )

    def test_one_package_counted_once(self):
        row = failing("a", "ModuleNotFoundError: No module named 'six'")
        row["builds"].append({**row["builds"][0], "system": "aarch64-linux"})
        rows = [
            row,
            failing("b", "No module named 'six'"),
            failing("c", "No module named 'six'"),
        ]
        [group] = causes.build_groups(rows)
        self.assertEqual(group["count"], 3)

    def test_the_bots_causes(self):
        rows = [
            {"name": "a", "updateFailure": True, "update": {"failedBecause": "hash"}},
            {"name": "b", "updateFailure": True, "update": {"failedBecause": "hash"}},
            {"name": "c", "updateFailure": True, "update": {}},
            {"name": "d", "updateFailure": False},
        ]
        self.assertEqual(causes.bot_causes(rows), {"hash": 2, "other": 1})


if __name__ == "__main__":
    unittest.main()
