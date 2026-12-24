# authentik integration icons

One folder per guide in `authentik/website/integrations/*/*/index.mdx` (264 unique slugs), laid out like the [Home Assistant brands](https://github.com/home-assistant/brands) repo.

## Layout

The names end in `_light` / `_dark` so authentik can use `icons/<slug>/icon_$theme`. The extension is optional for icons: `_redirects` rewrites those URLs to the SVG or PNG.

```
icons/<slug>/icon_light.<svg|png>   square icon, for light backgrounds
icons/<slug>/icon_dark.<svg|png>    for dark backgrounds
icons/<slug>/logo_light.<svg|png>   the brand's logo, in its own aspect ratio
icons/<slug>/logo_dark.<svg|png>    for dark backgrounds
```

All four files always exist. Gaps are filled the way the Home Assistant server does it, but as copies, because a plain bucket can't fall back on its own:

- `icon_dark` falls back to `icon_light`, inverted (hue kept) for the mostly dark icons listed in `INVERT` in `fetch.py`.
- `logo_light` falls back to `icon_light`.
- `logo_dark` falls back to `logo_light` if there is a real logo, otherwise to `icon_dark`.

The `variants` field in `manifest.json` lists which files are real rather than fallback copies.

`icons/` is generated output: `fetch.py` deletes and rebuilds it on every run. Don't edit it by hand.

## Image rules

These follow Home Assistant's [image specification](https://github.com/home-assistant/brands#image-specification):

- **Formats:** SVG or PNG only. ICO, JPG and WebP sources are converted to PNG.
- **PNG icons:** trimmed, padded to a square and resized to 256×256.
- **PNG logos:** trimmed and resized so the short side is 128–256px.
- **PNG compression:** PNGs are saved compressed. They aren't interlaced, because Pillow can't write interlaced PNGs.
- **SVG icons:** the viewBox is made square with the content centered. SVGs aren't trimmed, because that needs a renderer.
- **Wide sources:** an icon source more than 1.25× wider than tall (such as proftpd) is also used as the logo, and the icon is a square-padded copy of it.
- **Flagged, not fixed:** missing transparency, and rasters upscaled more than 1.5×. They appear in the `issues` field, in red in `index.html`, and in the `fetch.py` output. These need better source images.

## Files

- **`fetch.py`:** run it with `uv run fetch.py` (it pulls in Pillow). It downloads into the cache `src/raw/<slug>/{icon_light,icon_dark}.<ext>`, skipping anything already cached, then builds `icons/`, `manifest.json`, `index.html` and the rewrites in `_redirects`.
  - To fetch an icon again, delete its folder under `src/raw/`.
  - Wrong collection matches go in `OVERRIDES`.
  - Dashboard Icons entries whose light and dark variants are labelled backwards go in `manual/`, the right way round.
  - Mostly dark icons without a dark variant go in `INVERT`, which makes their `icon_dark` an inverted copy.
  - `uv run fetch.py --validate [slug ...]` checks `manual/` (CI runs it on every PR for the slugs it touches). It fails on an unknown slug or file name, a PNG without transparency or with a baked-in checkerboard, and a raster upscaled more than 1.5×. Slugs in `ACCEPTED` only warn. It warns when a dark variant or a logo is missing.
- **`manual/<slug>/`:** your own `icon_light`, `icon_dark`, `logo_light` and `logo_dark` files. A manual `icon_light` replaces everything fetched for that slug. A manual `logo_light` on its own is added on top of the fetched icon. Guides that share a brand are symlinked folders, as in the Home Assistant repo (for example `ghes -> ghec`, `aws-alb -> aws`); `icons/` always gets real copies.
- **`manifest.json`:** for each slug, the source, the file for each role, `variants`, `issues`, original URL, license, brand guidelines URL and brand hex.
- **`integrations.tsv`:** slug, category, name and homepage, taken from the docs.
- **`misc/`:** icons from the old flat layout that aren't integrations, kept as-is. `fetch.py` doesn't touch them.
- **`_redirects`:** Netlify redirects from the old flat file names to `icons/<slug>/` or `misc/`, then the rewrites for icon URLs without an extension, which `fetch.py` generates.
- **`index.html`:** contact sheet grouped by quality (missing, issues, icon only, partial, complete), showing each icon next to its logo, with a toggle between light and dark grey backgrounds.

## Sources (in priority order)

| Source | Count | Format | License of the collection |
|---|---|---|---|
| `manual/` (hand-picked, copied from `icons-temp`; wins over everything else) | 67 | mixed | none |
| [Dashboard Icons](https://github.com/homarr-labs/dashboard-icons) (dark variants included where the collection has them) | 161 | color SVG (PNG for some) | Apache-2.0 |
| [Simple Icons](https://simpleicons.org) | 9 | one-color SVG, filled with the brand hex | CC0-1.0 |
| Vendor favicon (the site's `<link rel=icon>`, then `/favicon.ico`, then Google's s2 favicon service) | 27 | mixed | none, taken from the vendor directly |
