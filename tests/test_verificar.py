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


# The tiled background of the real style.css: an SVG in a data URI. It holds
# xmlns='http://...', which is a namespace name, not a resource to load.
DATA_URI_BG = ("url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' "
               "width='24' height='24'%3E%3Cpath fill='%2363733a' d='M5 5h1v1h-1z'/%3E"
               "%3C/svg%3E\")")

SVG_HEAD = ('<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 8 8">')


class SvgTests(SiteCase):

    def svg(self, body, name="art.svg"):
        path = self.site / name
        path.write_text(f"{SVG_HEAD}{body}</svg>", encoding="utf-8")
        return path

    def test_clean_svg_with_namespaces_passes(self):
        self.page('<img src="art.svg" alt="">')
        (self.site / "local.png").write_bytes(b"\x89PNG")
        self.svg('<title>t</title><g id="dot"><path d="M0 0h1v1h-1z"/></g>'
                 '<use href="#dot"/><use xlink:href="#dot"/>'
                 '<image href="local.png" width="1" height="1"/>'
                 '<a xlink:href="https://github.com/x/y"><path d="M1 1h1v1h-1z"/></a>')
        self.assertEqual(verificar.check_site(self.site), [])

    def test_svg_forbidden_tags_fail(self):
        self.page("")
        self.svg('<script>alert(1)</script>'
                 '<rect width="1" height="1" onload="x()"/>'
                 '<foreignObject><iframe src="art.svg"></iframe></foreignObject>')
        problems = " | ".join(verificar.check_site(self.site))
        self.assertIn("site/art.svg: forbidden <script> element", problems)
        self.assertIn("site/art.svg: forbidden inline event handler onload=", problems)
        self.assertIn("site/art.svg: forbidden <iframe> element", problems)

    def test_svg_links_are_checked(self):
        self.page("")
        self.svg('<a href="https://example.com/">a</a>'
                 '<a xlink:href="javascript:alert(1)">b</a>'
                 '<a xlink:href="nope.html">c</a>')
        problems = " | ".join(verificar.check_site(self.site))
        self.assertIn("site/art.svg: host not allowed (example.com)", problems)
        self.assertIn("site/art.svg: not https: javascript:", problems)
        self.assertIn("site/art.svg: missing file: nope.html", problems)

    def test_xlink_href_is_checked_in_html(self):
        self.page('<svg><a xlink:href="https://example.com/">x</a></svg>')
        problems = " | ".join(verificar.check_site(self.site))
        self.assertIn("site/index.html: host not allowed (example.com)", problems)

    def test_image_and_use_with_external_url_fail(self):
        # github.com is an allowed host for links, but not for loaded resources.
        self.page('<svg><image href="https://github.com/a.png"/>'
                  '<use xlink:href="//github.com/s.svg#x"/></svg>')
        self.svg('<image xlink:href="https://github.com/a.png"/>'
                 '<use href="https://github.com/s.svg#x"/>')
        problems = " | ".join(verificar.check_site(self.site))
        self.assertIn("site/index.html: forbidden external resource in <image>", problems)
        self.assertIn("site/index.html: forbidden external resource in <use>", problems)
        self.assertIn("site/art.svg: forbidden external resource in <image>", problems)
        self.assertIn("site/art.svg: forbidden external resource in <use>", problems)


class InlineCssTests(SiteCase):

    def test_external_url_in_style_element_fails(self):
        self.page("<style>body { background: url(https://example.com/a.png); }</style>")
        self.assertEqual(verificar.check_site(self.site),
                         ["site/index.html: external resource in inline CSS"])

    def test_import_in_style_element_fails(self):
        self.page("<style>@import 'other.css';</style>")
        self.assertEqual(verificar.check_site(self.site),
                         ["site/index.html: external resource in inline CSS"])

    def test_external_url_in_style_attribute_fails(self):
        self.page('<p style="background: url(&quot;//github.com/a.png&quot;)">p</p>')
        self.assertEqual(verificar.check_site(self.site),
                         ["site/index.html: external resource in inline CSS"])

    def test_external_url_in_svg_style_fails(self):
        self.page("")
        (self.site / "art.svg").write_text(
            f"{SVG_HEAD}<style>rect {{ fill: url(https://example.com/p.svg#g); }}"
            "</style></svg>", encoding="utf-8")
        self.assertEqual(verificar.check_site(self.site),
                         ["site/art.svg: external resource in inline CSS"])

    def test_data_uri_passes_everywhere(self):
        attr = DATA_URI_BG.replace('"', "&quot;")
        self.page(f"<style>body {{ background-image: {DATA_URI_BG}; }}</style>"
                  f'<p style="background-image: {attr}">p</p>')
        (self.site / "style.css").write_text(
            f"body {{ background-image: {DATA_URI_BG}; }}", encoding="utf-8")
        self.assertEqual(verificar.check_site(self.site), [])

    def test_unclosed_style_element_fails(self):
        # Browsers apply a <style> that is never closed, so it is checked too.
        (self.site / "index.html").write_text(
            "<p>x</p><style>body { background: url(https://example.com/a.png) }",
            encoding="utf-8")
        self.assertEqual(verificar.check_site(self.site),
                         ["site/index.html: external resource in inline CSS"])

    def test_self_closing_style_does_not_swallow_text(self):
        # <style/> is valid in SVG. Text after it is not CSS.
        self.page("<svg><style/></svg><p>Read @import and url(//x) in the docs.</p>")
        self.assertEqual(verificar.check_site(self.site), [])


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
