"""Pre-commit check for this site. Standard library only.

Run from anywhere:  py -I verificar.py   (or: python3 -I verificar.py)

It checks three things and exits with a non-zero code if any fails:
  1. Every internal link and asset in site/**/*.html and site/**/*.svg points
     to a file that exists.
  2. Every external link is https to an allowed host, or a mailto: address.
     No <script>, no <iframe>, no inline event handlers, no author or generator
     meta tags, no <image> or <use> loading an external URL, and no @import or
     external url() in *.css files, <style> elements or style="..." attributes.
  3. No blocked term appears, case-insensitively, in any file that git would
     commit (tracked plus untracked, minus .gitignore) or in its path.

The blocked terms live in blocklist.local.txt next to this script, one per
line, with # for comments. That file is ignored by git on purpose: the terms
themselves are what must never be published. If it is missing or empty, the
check fails instead of passing silently.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
SITE_DIRNAME = "site"
TERMS_FILENAME = "blocklist.local.txt"
ALLOWED_HOSTS = {"github.com"}
SKIP_DIRS = {".git", "__pycache__"}
MAILTO_RE = re.compile(r"^mailto:[^@\s/]+@[^@\s/]+\.[a-z]{2,}$", re.IGNORECASE)
# url(http://...), url(https://...) or url(//...), with or without quotes.
# A data: URI passes even if it holds xmlns='http://...' inside.
CSS_EXTERNAL_RE = re.compile(r"url\(\s*['\"]?(https?:)?//")


# ---------------------------------------------------------------- terms

def load_terms(path: Path) -> list[str]:
    """Read blocked terms. Raises FileNotFoundError or ValueError."""
    if not path.is_file():
        raise FileNotFoundError(f"blocked-terms file not found: {path.name}")
    terms = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        term = raw.strip()
        if term and not term.startswith("#"):
            terms.append(term.lower())
    if not terms:
        raise ValueError(f"blocked-terms file is empty: {path.name}")
    return terms


def files_to_commit(root: Path) -> list[Path]:
    """Files git would commit. Falls back to a walk if root is not a repo."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached",
             "--others", "--exclude-standard"],
            capture_output=True, check=True,
        ).stdout
        names = [n for n in out.decode("utf-8").split("\0") if n]
        # A tracked file deleted from disk is not something to scan.
        return sorted({root / n for n in names if (root / n).is_file()})
    except (OSError, subprocess.CalledProcessError):
        found = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                if name != TERMS_FILENAME:
                    found.append(Path(dirpath) / name)
        return sorted(found)


def scan_terms(root: Path, files: list[Path], terms: list[str]) -> list[str]:
    """Return one problem line per (file, line, term) hit."""
    problems = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        rel_lower = rel.lower()
        for term in terms:
            if term in rel_lower:
                problems.append(f"{rel}: blocked term in file path: {term!r}")
        text = path.read_bytes().decode("utf-8", errors="replace").lower()
        for number, line in enumerate(text.splitlines(), start=1):
            for term in terms:
                if term in line:
                    problems.append(f"{rel}:{number}: blocked term {term!r}")
    return problems


# ---------------------------------------------------------------- links

class _PageParser(HTMLParser):
    """Collects link targets, element ids and forbidden tags."""

    # xmlns and xmlns:xlink are namespace names, not links: they are not here.
    URL_ATTRS = {"href", "xlink:href", "src", "action", "poster", "data"}
    # SVG elements that load what they point to; an external URL is forbidden.
    LOADING_TAGS = {"image", "use"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.urls: list[str] = []
        self.ids: set[str] = set()
        self.forbidden: list[str] = []
        self.css: list[str] = []   # <style> contents and style="..." values
        self._in_style = False

    def handle_starttag(self, tag, attrs):
        self._tag(tag, attrs)
        if tag == "style":
            self._in_style = True
            self.css.append("")

    def handle_startendtag(self, tag, attrs):
        # A self-closing <style/> (valid in SVG) has no contents to collect.
        self._tag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_style:
            self.css[-1] += data

    def close(self):
        super().close()
        # A <style> that is never closed stays in rawdata, but browsers still
        # apply it, so it is checked like any other CSS.
        if self._in_style and self.rawdata:
            self.css[-1] += self.rawdata

    def _tag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        if tag in ("script", "iframe"):
            self.forbidden.append(f"<{tag}> element")
        if tag == "meta" and (attrs.get("name") or "").lower() in ("author", "generator"):
            self.forbidden.append(f'<meta name="{attrs["name"]}">')
        for name, value in attrs.items():
            if name in self.URL_ATTRS and value is not None:
                url = value.strip()
                if tag in self.LOADING_TAGS and (urlsplit(url).scheme
                                                 or url.startswith("//")):
                    self.forbidden.append(f"external resource in <{tag}>: {url}")
                else:
                    self.urls.append(url)
            if name == "style" and value is not None:
                self.css.append(value)
            if name.startswith("on"):
                self.forbidden.append(f"inline event handler {name}=")


def external_css(text: str) -> bool:
    """True if CSS text imports or loads anything from outside the site."""
    text = text.lower()
    return "@import" in text or bool(CSS_EXTERNAL_RE.search(text))


def check_url(url: str, page: Path, site: Path, ids: set[str]) -> str | None:
    """Return a problem description, or None if the URL is fine."""
    if not url:
        return "empty link"
    lower = url.lower()
    if lower.startswith("mailto:"):
        return None if MAILTO_RE.match(url) else f"malformed mailto: {url}"
    if lower.startswith("//"):
        return f"protocol-relative link (use https): {url}"
    parts = urlsplit(url)
    if parts.scheme:
        if parts.scheme.lower() != "https":
            return f"not https: {url}"
        if (parts.hostname or "") not in ALLOWED_HOSTS:
            return f"host not allowed ({parts.hostname}): {url}"
        return None
    # Internal link.
    if not parts.path:
        if parts.fragment and parts.fragment not in ids:
            return f"anchor not found: #{parts.fragment}"
        return None
    path = unquote(parts.path)
    base = site if path.startswith("/") else page.parent
    target = (base / path.lstrip("/")).resolve()
    if path.endswith("/"):
        target = target / "index.html"
    try:
        target.relative_to(site.resolve())
    except ValueError:
        return f"link leaves the site folder: {url}"
    if not target.is_file():
        return f"missing file: {url}"
    return None


def check_site(site: Path) -> list[str]:
    problems = []
    pages = sorted(site.rglob("*.html"))
    if not pages:
        return [f"no HTML files in {site.name}/"]
    # SVG files go through the same parser and the same rules as HTML.
    for page in pages + sorted(site.rglob("*.svg")):
        rel = page.relative_to(site).as_posix()
        parser = _PageParser()
        parser.feed(page.read_text(encoding="utf-8"))
        parser.close()
        for item in parser.forbidden:
            problems.append(f"{SITE_DIRNAME}/{rel}: forbidden {item}")
        for url in parser.urls:
            problem = check_url(url, page, site, parser.ids)
            if problem:
                problems.append(f"{SITE_DIRNAME}/{rel}: {problem}")
        if any(external_css(text) for text in parser.css):
            problems.append(f"{SITE_DIRNAME}/{rel}: external resource in inline CSS")
    for css in sorted(site.rglob("*.css")):
        if external_css(css.read_text(encoding="utf-8")):
            problems.append(f"{SITE_DIRNAME}/{css.relative_to(site).as_posix()}: "
                            "external resource in CSS")
    return problems


# ---------------------------------------------------------------- main

def main(root: Path = ROOT) -> int:
    problems: list[str] = []

    site = root / SITE_DIRNAME
    if site.is_dir():
        problems += check_site(site)
    else:
        problems.append(f"missing folder: {SITE_DIRNAME}/")

    files = files_to_commit(root)
    try:
        terms = load_terms(root / TERMS_FILENAME)
    except (FileNotFoundError, ValueError) as exc:
        problems.append(str(exc))
    else:
        problems += scan_terms(root, files, terms)
        print(f"Scanned {len(files)} files for {len(terms)} blocked terms.")

    if problems:
        for line in problems:
            print("FAIL", line)
        print(f"{len(problems)} problem(s).")
        return 1
    print("OK: links and blocked terms clean.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
