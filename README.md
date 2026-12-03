# boyo404.github.io

Source for https://boyo404.github.io: one HTML page, a 404 page, a stylesheet and pixel-art SVG images (two mascots, a bicycle and a hiking boot, six section icons, two section rules and a favicon). No JavaScript, no web fonts, no analytics, no build step.

## Layout

- `site/` is the only folder that gets published.
- `.github/workflows/static.yml` deploys `site/` to GitHub Pages on every push to `main`. It is the official `pages/static.yml` starter workflow with three changes, noted at the top of the file. In the repository settings, Pages must use "GitHub Actions" as its source.
- `verificar.py` is the check to run by hand before each commit. No git hook runs it.

## Check before committing

```
python -I verificar.py
python -I -m unittest discover -s tests -v
```

On Windows, use `py` instead of `python`. Both commands exit with a non-zero code if anything fails.

`verificar.py` uses only the standard library. It checks that internal links point to files that exist, that external links are https to github.com or mailto, that pages and SVG images have no scripts, event handlers, iframes, external CSS resources (inline styles included) or author and generator tags, that `<image>` and `<use>` load nothing external, and that no blocked term appears in any file git would commit. The blocked terms live in `blocklist.local.txt`, one per line, which is ignored by git so the list itself is never published. If that file is missing, the check fails.

## Preview locally

```
python -m http.server --directory site 8000
```

Then open http://localhost:8000. The 404 page uses root paths, so it only looks right when served this way.
