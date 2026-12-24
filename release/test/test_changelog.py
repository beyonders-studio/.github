"""changelog.py's edits. Run: python3 -m unittest discover -s release/test"""

import importlib.util
import io
import os
import shutil
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout

spec = importlib.util.spec_from_file_location(
    "changelog", os.path.join(os.path.dirname(__file__), "..", "changelog.py")
)
changelog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(changelog)


def text(s):
    return textwrap.dedent(s).lstrip("\n")


class ChangelogTest(unittest.TestCase):
    def file(self, content):
        fd, path = tempfile.mkstemp(suffix="CHANGELOG.md")
        with os.fdopen(fd, "w") as f:
            f.write(text(content))
        self.addCleanup(os.remove, path)
        return path

    def read(self, path):
        with open(path) as f:
            return f.read()

    def test_stamp_names_unreleased_for_the_release(self):
        path = self.file("""
            # Changelog

            ## [Unreleased]

            ### Fixed

            - A fix.

            ## [1.0.0] - 2026-01-01

            ### Added

            - The start.
        """)
        changelog.stamp(path, "1.1.0", "2026-12-23")
        self.assertEqual(
            self.read(path),
            text("""
                # Changelog

                ## [Unreleased]

                ## [1.1.0] - 2026-12-23

                ### Fixed

                - A fix.

                ## [1.0.0] - 2026-01-01

                ### Added

                - The start.
            """),
        )

    def test_stamp_drops_what_a_backport_already_shipped(self):
        path = self.file("""
            ## [Unreleased]

            ### Added

            - A feature.

            ### Fixed

            - The backported fix.
              With a second line.

            ## [1.0.1] - 2026-12-20

            ### Fixed

            - The backported fix.
              With a second line.
        """)
        changelog.stamp(path, "1.1.0", "2026-12-23")
        self.assertEqual(
            self.read(path),
            text("""
                ## [Unreleased]

                ## [1.1.0] - 2026-12-23

                ### Added

                - A feature.

                ## [1.0.1] - 2026-12-20

                ### Fixed

                - The backported fix.
                  With a second line.
            """),
        )

    def test_fold_moves_entries_into_the_release(self):
        path = self.file("""
            ## [Unreleased]

            ### Fixed

            - The backported fix.

            ### Security

            - A patched hole.

            ## [1.1.0] - 2026-12-23

            ### Fixed

            - An earlier fix.

            ## [1.0.0] - 2026-01-01
        """)
        changelog.fold(path, "1.1.0")
        self.assertEqual(
            self.read(path),
            text("""
                ## [Unreleased]

                ## [1.1.0] - 2026-12-23

                ### Fixed

                - An earlier fix.
                - The backported fix.

                ### Security

                - A patched hole.

                ## [1.0.0] - 2026-01-01
            """),
        )

    def test_fold_keeps_blank_lines_between_spaced_entries(self):
        path = self.file("""
            ## [Unreleased]

            ### Fixed

            - The backported fix.

            ## [1.1.0] - 2026-12-23

            ### Fixed

            - One.

            - Two.
        """)
        changelog.fold(path, "1.1.0")
        self.assertTrue(self.read(path).endswith("- One.\n\n- Two.\n\n- The backported fix.\n"))

    def test_fold_refuses_text_that_is_not_an_entry(self):
        path = self.file("""
            ## [Unreleased]

            A paragraph someone wrote.

            ### Fixed

            - The fix.

            ## [1.1.0] - 2026-12-23
        """)
        with self.assertRaises(SystemExit):
            changelog.fold(path, "1.1.0")

    def test_section_links_pictures_at_the_commit(self):
        # A package's changelog, by the path relative to the repository's root
        # that the scripts pass.
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        os.makedirs(os.path.join(root, "apps/web"))
        with open(os.path.join(root, "apps/web/CHANGELOG.md"), "w") as f:
            f.write(text("""
                ## [1.1.0] - 2026-12-23

                ### Added

                - A view.

                  ![The view](docs/view.png)
                  ![Elsewhere](https://example.com/a.png)

                ## [1.0.0] - 2026-01-01
            """))
        cwd = os.getcwd()
        os.chdir(root)
        self.addCleanup(os.chdir, cwd)
        out = io.StringIO()
        with redirect_stdout(out):
            changelog.section("apps/web/CHANGELOG.md", "1.1.0", "o/r", "abc")
        self.assertIn("![The view](https://github.com/o/r/raw/abc/apps/web/docs/view.png)", out.getvalue())
        self.assertIn("![Elsewhere](https://example.com/a.png)", out.getvalue())
        self.assertNotIn("1.0.0", out.getvalue())

if __name__ == "__main__":
    unittest.main()
