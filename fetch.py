# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow"]
# ///
"""Fetch and build an icon set for every authentik integration.

Fetch: Dashboard Icons (color SVG) -> Simple Icons (mono SVG, tinted with brand hex) -> vendor
favicon, cached in src/raw/<slug>/{icon_light,icon_dark}.<ext> (skipped when already cached).
Build: manual/<slug>/ wins over the cache. icons/ is rebuilt from scratch every run, following the
Home Assistant brands rules (https://github.com/home-assistant/brands#image-specification).
Run: uv run fetch.py
"""

import io
import json
import re
import shutil
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

from PIL import Image, ImageChops

ROOT = Path(__file__).parent
OUT = ROOT / "icons"
RAW = ROOT / "src/raw"
MANUAL = ROOT / "manual"
ROLES = ["icon_light", "icon_dark", "logo_light", "logo_dark"]
WIDE = 1.25  # an icon source wider than this is also used as the logo
UPSCALE = 1.5  # flag rasters blown up more than this to reach the HA sizes
DI_CDN = "https://raw.githubusercontent.com/homarr-labs/dashboard-icons/main"  # jsDelivr 403s: repo > 50MB
# manual matches where name-matching fails or picks the wrong icon; "si:" = Simple Icons slug
OVERRIDES = {
    "dashy": "dashy", "claude-code": "claude-ai", "chatwoot": "chatwoot", "termix": "termix",
    "pangolin": "pangolin", "hashicorp-cloud": "si:hashicorp", "terraform-cloud": "hashicorp-terraform",
    "zot": "zot-registry", "splunk-enterprise": "splunk", "aruba-orchestrator": "aruba",
    "wg-easy": "wireguard", "macmon-nac": "macmon", "awx-tower": "awx", "docker-platforms": "docker",
    "proxmox-ve": "proxmox", "fleet": "fleetdm", "microsoft-saml": "microsoft",
    "everpure-flasharray": "pure-storage", "nutanix-pc": "nutanix", "nutanix-pe": "nutanix", "cisco-fmc": "cisco", "cisco-modeling-labs": "cisco",
    "globalprotect": "palo-alto", "palo-alto-ngfw": "palo-alto", "omada-controller": "omada",
    "vmware-cloud-director": "vmware", "vmware-cloud-foundation-9": "vmware",
    "mailcow-logs-viewer": "mailcow", "powerdns-admin": "powerdns",
}
# reviewed and fine despite their flagged issues: kept out of the "issues" group of index.html
ACCEPTED = {"absorb-lms", "engomo", "meshcentral", "phpipam", "pingone"}
# mostly dark icons without a dark variant: consumers should invert them (keeping the hue) on dark backgrounds
INVERT = {
    "amazon-business", "appsmith", "buildbuddy", "claude-code", "cursor", "datadog", "excalidash", "filex",
    "glitchtip", "hoop.dev", "jfrog-artifactory", "linkwarden", "mailcow-logs-viewer", "mattermost", "memos",
    "notion", "omnissa-workspace-one-access", "ovhcloud", "owncloud", "paperless-ng", "paperless-ngx",
    "personio", "placetel", "powerdns-admin", "qnap-nas", "tandoor", "truecommand", "zendesk",
}
SI_CDN = "https://cdn.jsdelivr.net/npm/simple-icons@16.40.0/icons"
UA = {"User-Agent": "Mozilla/5.0 (icon-fetch)"}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower().replace("+", "plus").replace("&", "and"))


def get(url: str) -> tuple[bytes, str]:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return r.read(), r.headers.get("Content-Type", "")


class IconLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[tuple[int, str]] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        rel = (a.get("rel") or "").lower()
        if tag != "link" or "icon" not in rel or not a.get("href"):
            return
        href = a["href"]
        size = max((int(n) for n in re.findall(r"(\d+)x\d+", a.get("sizes") or "")), default=0)
        # prefer svg, then apple-touch (180px), then sized pngs
        score = 1000 if href.split("?")[0].endswith(".svg") else size or (180 if "apple" in rel else 16)
        self.links.append((score, href))


def favicon(home: str) -> tuple[bytes, str, str] | None:
    try:
        html, _ = get(home)
        p = IconLinks()
        p.feed(html.decode("utf-8", "replace"))
        cands = [urljoin(home, h) for _, h in sorted(p.links, reverse=True)]
    except Exception:
        cands = []
    host = re.sub(r"^https?://([^/]+).*", r"\1", home)
    for url in cands + [urljoin(home, "/favicon.ico"), f"https://www.google.com/s2/favicons?domain={host}&sz=256"]:
        try:
            data, ctype = get(url)
        except Exception:
            continue
        ext = url.split("?")[0].rsplit(".", 1)[-1].lower()
        if ext not in {"svg", "png", "ico", "jpg", "jpeg", "webp"}:
            ext = "svg" if "svg" in ctype else "png" if "png" in ctype else "ico"
        if len(data) > 100 and not data.lstrip().startswith(b"<!"):
            return data, ext, url
    return None


def find(folder: Path, role: str) -> Path | None:
    return next(folder.glob(f"{role}.*"), None)


def checkerboard(im: Image.Image) -> bool:
    """An opaque corner of two light greys in similar amounts: a transparency grid painted into the image."""
    corner = im.convert("RGB").crop((0, 0, min(32, im.width), min(32, im.height)))
    top = sorted(corner.getcolors(1024) or [], reverse=True)[:2]
    area = corner.width * corner.height
    return len(top) == 2 and all(n >= area / 4 and min(c) >= 180 and max(c) - min(c) <= 8 for n, c in top)


def normalize(path: Path, role: str) -> tuple[bytes, str, float, list[str]]:
    """Apply the HA rules. Returns (data, ext, aspect ratio of the source, issues)."""
    data = path.read_bytes()
    if b"<svg" in data[:1000]:
        return normalize_svg(data.decode(), role)
    im = Image.open(io.BytesIO(data))  # ICO: Pillow picks the largest size
    im = im.convert("RGBA")
    issues = []
    opaque = im.getchannel("A").getextrema()[0] == 255
    bg = im.getpixel((0, 0)) if opaque else (0, 0, 0, 0)
    if opaque:
        issues.append("fake transparency (baked-in checkerboard)" if checkerboard(im) else "no transparency")
        bbox = ImageChops.difference(im.convert("RGB"), Image.new("RGB", im.size, bg[:3])).getbbox()
    else:
        bbox = im.getchannel("A").getbbox()
    im = im.crop(bbox) if bbox else im  # trim
    w, h = im.size
    if role.startswith("icon"):
        side = max(w, h)
        square = Image.new("RGBA", (side, side), bg)
        square.paste(im, ((side - w) // 2, (side - h) // 2))
        im, scale = square.resize((256, 256), Image.LANCZOS), 256 / side
    else:
        short = min(w, h)
        scale = 256 / short if short > 256 else 128 / short if short < 128 else 1
        im = im.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
    if scale > UPSCALE:
        issues.append(f"{role} upscaled {scale:.1f}x from {w}x{h}")
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue(), "png", w / h, issues


def normalize_svg(text: str, role: str) -> tuple[bytes, str, float, list[str]]:
    """Icons get a square viewBox (content centered). SVGs aren't trimmed: that needs a renderer."""
    tag = re.search(r"<svg\b[^>]*>", text).group(0)
    attr = lambda n: (m := re.search(rf"\s{n}\s*=\s*[\"']([^\"']*)[\"']", tag)) and m.group(1)
    try:
        if vb := attr("viewBox"):
            x, y, w, h = map(float, re.split(r"[\s,]+", vb.strip()))
        else:
            x, y, w, h = 0, 0, float(attr("width").removesuffix("px")), float(attr("height").removesuffix("px"))
    except (TypeError, ValueError):
        return text.encode(), "svg", 1.0, ["svg without usable viewBox"]
    aspect = w / h
    if role.startswith("icon") and w != h:
        side = max(w, h)
        x, y, w, h = x - (side - w) / 2, y - (side - h) / 2, side, side
    new_tag = re.sub(r"\s(viewBox|width|height)\s*=\s*[\"'][^\"']*[\"']", "", tag)
    new_tag = new_tag.replace("<svg", f'<svg viewBox="{x:g} {y:g} {w:g} {h:g}"', 1)
    return text.replace(tag, new_tag, 1).encode(), "svg", aspect, []


def build(row: dict) -> None:
    """Write icons/<slug>/<role>.<ext> for all four roles, filling gaps like HA's server does."""
    slug = row["slug"]
    src = {role: find(MANUAL / slug, role) for role in ROLES}
    if not src["icon_light"]:
        src["icon_light"], src["icon_dark"] = find(RAW / slug, "icon_light"), find(RAW / slug, "icon_dark")
    else:
        row["source"] = "manual"
    if not (src["icon_light"] or src["logo_light"]):
        return
    out = OUT / slug
    out.mkdir(parents=True, exist_ok=True)  # a slug can be listed under two categories
    files, issues, real = {}, [], []
    has_logo = bool(src["logo_light"] or src["logo_dark"])  # a real logo: never derive one from a wide icon
    for role in ROLES:
        if not src[role]:
            continue
        data, ext, aspect, problems = normalize(src[role], role)
        (out / f"{role}.{ext}").write_bytes(data)
        files[role] = f"{role}.{ext}"
        real.append(role)
        issues += problems
        logo = role.replace("icon", "logo")
        if role.startswith("icon") and aspect > WIDE and not has_logo:
            src[logo] = src[role]  # a wide "icon" is really a logo: square-padded icon + original logo
    # fallbacks: icon_dark <- icon_light, logo_light <- icon_light, logo_dark <- logo_light (if a real one) else icon_dark
    files.setdefault("icon_light", files.get("logo_light"))
    for role, fallback in [("icon_dark", "icon_light"), ("logo_light", "icon_light"),
                           ("logo_dark", "logo_light" if "logo_light" in real else "icon_dark")]:
        if role not in files:
            name = role + Path(files[fallback]).suffix
            shutil.copy(out / files[fallback], out / name)
            files[role] = name
    row |= {role: f"{slug}/{files[role]}" for role in ROLES}
    row |= {"variants": real, "issues": "; ".join(dict.fromkeys(issues))}
    if slug in INVERT:
        assert "icon_dark" not in real, f"{slug}: has a real icon_dark, remove it from INVERT"
        row["invert"] = True


def check() -> None:
    """Self-check of the build output against the layout and HA size rules."""
    for folder in OUT.iterdir():
        files = sorted(f.stem for f in folder.iterdir())
        assert files == sorted(ROLES), f"{folder.name}: {files}"
        for f in folder.iterdir():
            assert f.suffix in (".svg", ".png"), f
            if f.suffix == ".png":
                w, h = Image.open(f).size
                ok = (w, h) == (256, 256) if f.stem.startswith("icon") else 128 <= min(w, h) <= 256
                assert ok, f"{f}: {w}x{h}"


def validate(slugs: list[str]) -> int:
    """CI check of manual/<slug>/ (all slugs if none given): errors fail, gaps only warn."""
    known = {line.split("\t")[0] for line in (ROOT / "integrations.tsv").read_text().splitlines()}
    errors = 0
    for slug in slugs or sorted(d.name for d in MANUAL.iterdir() if d.is_dir()):
        folder = MANUAL / slug
        if not folder.is_dir():
            continue  # folder deleted in this change
        problems = [] if slug in known else [(folder, "error", "slug not in integrations.tsv")]
        for f in sorted(folder.iterdir()):
            if f.stem not in ROLES:
                problems.append((f, "error", f"unknown file: name it one of {', '.join(ROLES)}"))
                continue
            level = "warning" if slug in ACCEPTED else "error"
            problems += [(f, level, issue) for issue in normalize(f, f.stem)[3]]
        has_logo = find(folder, "logo_light")
        for role, what in [("icon_dark", "no icon_dark, icon_light is used on dark backgrounds"),
                           ("logo_light", "no logo_light, the brand logo falls back to icon_light"),
                           ("logo_dark", "no logo_dark, logo_light is used on dark backgrounds")]:
            if not find(folder, role) and (role != "logo_dark" or has_logo):
                problems.append((folder, "warning", what))
        for path, level, msg in problems:
            print(f"::{level} file={path.relative_to(ROOT)}::{slug}: {msg}")
            errors += level == "error"
    print(f"{errors} error(s)")
    return 1 if errors else 0


def fetch(row: dict, di, di_svg, di_png, di_meta, si) -> None:
    """Download the icon (and DI dark variant) into src/raw/<slug>/ unless already there."""
    slug, home = row["slug"], row["homepage"]
    raw = RAW / slug
    raw.mkdir(parents=True, exist_ok=True)
    existing = find(raw, "icon_light")
    keys = [norm(slug), norm(row["name"])]
    di_hit = next((di[k] for k in keys if k in di), None)
    si_hit = next((si[k] for k in keys if k in si), None)
    if (o := OVERRIDES.get(slug)) and o.startswith("si:"):
        di_hit, si_hit = None, si[norm(o[3:])]
    elif o:
        di_hit = o
    if di_hit and (di_hit in di_svg or di_hit in di_png or di_hit in OVERRIDES.values()):
        # DI "colors": "dark" = dark-coloured variant (for light bg), "light" = light-coloured (for dark bg)
        colors = di_meta.get(di_hit, {}).get("colors", {})
        di_hit = colors.get("dark", di_hit)
        if (dark_hit := colors.get("light")) and dark_hit != di_hit and not find(raw, "icon_dark"):
            dext = "svg" if dark_hit in di_svg else "png"
            (raw / f"icon_dark.{dext}").write_bytes(get(f"{DI_CDN}/{dext}/{dark_hit}.{dext}")[0])
        ext = "svg" if di_hit in di_svg else "png"
        url = f"{DI_CDN}/{ext}/{di_hit}.{ext}"
        row |= {"source": "dashboard-icons", "url": url, "license": "Apache-2.0 (collection); trademark of owner"}
        if not existing:
            try:
                data = get(url)[0]
            except Exception:  # tree.json sometimes lists an svg that isn't there
                ext, row["url"] = "png", f"{DI_CDN}/png/{di_hit}.png"
                data = get(row["url"])[0]
            (raw / f"icon_light.{ext}").write_bytes(data)
    elif si_hit:
        lic = si_hit.get("license", {}).get("type", "CC0-1.0")
        row |= {
            "source": "simple-icons",
            "url": f"{SI_CDN}/{si_hit['slug']}.svg",
            "license": f"{lic} (collection); trademark of owner",
            "guidelines": si_hit.get("guidelines", ""),
            "brand_hex": si_hit["hex"],
        }
        if not existing:
            data = get(row["url"])[0].replace(b"<svg ", f'<svg fill="#{si_hit["hex"]}" '.encode(), 1)
            (raw / "icon_light.svg").write_bytes(data)
    elif home:
        row |= {"source": "vendor-favicon", "license": "unlicensed; trademark of owner"}
        if not existing:
            if not (hit := favicon(home)):
                raise RuntimeError("no favicon found")
            data, ext, row["url"] = hit
            (raw / f"icon_light.{ext}").write_bytes(data)
    else:
        raise RuntimeError("no match and no homepage")


def main():
    di_tree = json.loads((ROOT / "src/di-tree.json").read_text())
    di_meta = json.loads((ROOT / "src/di-metadata.json").read_text())
    di_svg = {n[:-4] for n in di_tree["svg"]}
    di_png = {n[:-4] for n in di_tree["png"]}
    di = {}
    for name in di_meta:
        for key in [name, *di_meta[name].get("aliases", [])]:
            di.setdefault(norm(key), name)
    si_data = json.loads((ROOT / "src/simple-icons.json").read_text())
    si = {}
    for icon in si_data if isinstance(si_data, list) else si_data["icons"]:
        for key in [icon["slug"], icon["title"]]:
            si.setdefault(norm(key), icon)

    shutil.rmtree(OUT, ignore_errors=True)
    rows = []
    for line in (ROOT / "integrations.tsv").read_text().splitlines():
        slug, cat, name, home = (line.split("\t") + [""] * 4)[:4]
        if seen := next((r for r in rows if r["slug"] == slug), None):  # one guide slug under two categories
            seen["category"] += f" {cat}"
            seen["homepage"] = seen["homepage"] or home
            continue
        row = {"slug": slug, "category": cat, "name": name, "homepage": home}
        if not find(MANUAL / slug, "icon_light"):
            try:
                fetch(row, di, di_svg, di_png, di_meta, si)
            except Exception as e:
                row["error"] = str(e)
        build(row)
        row.setdefault("source", "MISSING")
        print(f"{row['source']:16} {slug} {row.get('issues', '')}")
        rows.append(row)
    check()

    (ROOT / "manifest.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")

    html = [
        "<html><head><meta charset=utf-8><title>Integration icons</title><style>",
        "body{font:11px sans-serif;background:#d4d4d4;color:#222;margin:16px} body.dark{background:#2e2e2e;color:#ddd}",
        "body.dark .l, body:not(.dark) .d{display:none} .g{display:flex;flex-wrap:wrap;gap:12px}",
        ".c{width:170px;text-align:center} .i{width:48px;height:48px} .o{height:32px;max-width:110px;margin-left:8px}",
        "img{object-fit:contain;vertical-align:middle} .v{color:#2a8a5a;font-weight:bold} .x{color:#d33}",
        "</style></head><body>",
        "<button onclick=\"document.body.classList.toggle('dark')\">toggle light / dark</button>",
        "<p>Each card: square icon, then logo. <span class=v>D</span> = real dark icon, "
        "<span class=v>L</span> = real logo; otherwise they fall back to the icon. "
        "<span class=x>red</span> = quality issue. Hover a name for its source and issues.</p>",
    ]
    def tier(r: dict) -> str:
        real = r.get("variants", [])
        if not real:
            return "missing"
        if r.get("issues") and r["slug"] not in ACCEPTED:
            return "issues"
        return "complete" if len(real) == len(ROLES) else "partial" if len(real) > 1 else "icon only"

    for name in ["missing", "issues", "icon only", "partial", "complete"]:
        group = sorted((r for r in rows if tier(r) == name), key=lambda r: r["slug"])
        html.append(f"<h2>{name} ({len(group)})</h2><div class=g>")
        for r in group:
            img = ""
            if r.get("icon_light"):
                img = (f"<span class=l><img class=i src='icons/{r['icon_light']}'><img class=o src='icons/{r['logo_light']}'></span>"
                       f"<span class=d><img class=i src='icons/{r['icon_dark']}'><img class=o src='icons/{r['logo_dark']}'></span>")
            real = r.get("variants", [])
            marks = ("D" if "icon_dark" in real else "") + ("L" if "logo_light" in real else "")
            title = "; ".join(filter(None, [r["source"], r.get("issues"), r.get("error")]))
            cls = " class=x" if tier(r) == "issues" else ""
            html.append(f"<div class=c>{img}<br><span{cls} title='{title}'>{r['slug']}</span> <span class=v>{marks}</span></div>")
        html.append("</div>")
    (ROOT / "index.html").write_text("\n".join(html) + "</body></html>\n")



if __name__ == "__main__":
    sys.exit(validate(sys.argv[2:])) if sys.argv[1:2] == ["--validate"] else main()
