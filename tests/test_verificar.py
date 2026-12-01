"""Tests for verificar.py. The blocked terms here are made up on purpose.

Run:  py -I -m unittest discover -s tests -v
"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verificar  # noqa: E402

PAGE = """<!doctype html><html lang="en"><head>
<link rel="stylesheet" href="style.css"></head><body>
<h2 id="top">Hi</h2>
{body}
</body></html>"""


class SiteCase(unittest.TestCase):
    """Builds a throwaway repo layout (not a git repo) per test."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.site = self.root / "site"
        self.site.mkdir()
        (self.site / "style.css").write_text("body { color: black; }", encoding="utf-8")
        (self.root / verificar.TERMS_FILENAME).write_text(
            "# fictitious terms\nzorblax\nq:\\fake\\dir\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def page(self, body, name="index.html"):
        path = self.site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(PAGE.format(body=body), encoding="utf-8")
        return path

    def run_main(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = verificar.main(self.root)
        return code, out.getvalue()


class LinkTests(SiteCase):

    def test_clean_site_passes(self):
        self.page('<a href="https://github.com/x/y">r</a> '
                  '<a href="mailto:someone@example.com">m</a> '
                  '<a href="#top">t</a> <a href="/">home</a>')
        self.assertEqual(verificar.check_site(self.site), [])
        code, out = self.run_main()
        self.assertEqual(code, 0, out)

    def test_missing_internal_file_fails(self):
        self.page('<a href="nope.html">x</a>')
        problems = verificar.check_site(self.site)
        self.assertTrue(any("missing file: nope.html" in p for p in problems))

    def test_root_relative_link_resolves_against_site(self):
        # 404.html is served at any depth, so it uses /style.css.
        self.page("")
        deep = self.site / "deep"
        deep.mkdir()
        (deep / "404.html").write_text(
            '<link rel="stylesheet" href="/style.css"><a href="/">h</a>',
            encoding="utf-8")
        self.assertEqual(verificar.check_site(self.site), [])
        # The same file with a relative href does not resolve from deep/.
        (deep / "404.html").write_text('<link href="style.css">', encoding="utf-8")
        self.assertEqual(verificar.check_site(self.site),
                         ["site/deep/404.html: missing file: style.css"])

    def test_http_and_foreign_hosts_fail(self):
        self.page('<a href="http://github.com/x">a</a>'
                  '<a href="https://example.com/">b</a>'
                  '<a href="//github.com/x">c</a>'
                  '<a href="javascript:alert(1)">d</a>')
        problems = " | ".join(verificar.check_site(self.site))
        self.assertIn("not https: http://github.com/x", problems)
        self.assertIn("host not allowed (example.com)", problems)
        self.assertIn("protocol-relative", problems)
        self.assertIn("not https: javascript:", problems)

    def test_missing_anchor_and_escape_fail(self):
        self.page('<a href="#nowhere">a</a><a href="../secret.txt">b</a>')
        problems = " | ".join(verificar.check_site(self.site))
        self.assertIn("anchor not found: #nowhere", problems)
        self.assertIn("leaves the site folder", problems)

    def test_forbidden_tags_fail(self):
        self.page('<script src="x.js"></script><meta name="Generator" content="x">'
                  '<p onclick="x()">p</p>')
        problems = " | ".join(verificar.check_site(self.site))
        self.assertIn("<script> element", problems)
        self.assertIn('<meta name="Generator">', problems)
        self.assertIn("inline event handler onclick=", problems)

    def test_external_css_resource_fails(self):
        self.page("")
        (self.site / "style.css").write_text(
            "@import url('https://fonts.example/x.css');", encoding="utf-8")
        problems = verificar.check_site(self.site)
        self.assertTrue(any("external resource in CSS" in p for p in problems))


class TermTests(SiteCase):

    def test_term_found_case_insensitive_with_line(self):
        self.page("")
        (self.root / "README.md").write_text("ok\nBy ZorBlax\n", encoding="utf-8")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("README.md:2: blocked term 'zorblax'", out)

    def test_windows_path_term_with_backslashes(self):
        self.page("<p>See Q:\\Fake\\Dir\\notes</p>")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("blocked term 'q:\\\\fake\\\\dir'", out)

    def test_term_in_file_name(self):
        self.page("")
        (self.root / "zorblax-notes.txt").write_text("clean", encoding="utf-8")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("blocked term in file path", out)

    def test_terms_file_itself_is_not_scanned_outside_git(self):
        self.page("")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)

    def test_missing_terms_file_fails(self):
        self.page("")
        (self.root / verificar.TERMS_FILENAME).unlink()
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("blocked-terms file not found", out)

    def test_empty_terms_file_fails(self):
        self.page("")
        (self.root / verificar.TERMS_FILENAME).write_text("# only a comment\n\n",
                                                          encoding="utf-8")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("blocked-terms file is empty", out)

    def test_non_utf8_file_does_not_crash(self):
        self.page("")
        (self.root / "data.bin").write_bytes(b"\xff\xfe zorblax \x00")
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("data.bin:1: blocked term 'zorblax'", out)


if __name__ == "__main__":
    unittest.main()
