"""
Logo Collection Agent — optimized with thread-parallel HEAD probing
"""

import os
import re
import time
import urllib.parse
import concurrent.futures
import openpyxl
import requests
from bs4 import BeautifulSoup
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────────
EXCEL_FILE  = "Logo.xlsx"
OUTPUT_DIR  = Path("logos")
LOG_FILE    = "logo_collection_log.txt"
FETCH_TIMEOUT = 10     # homepage fetch
HEAD_TIMEOUT  = 3      # common-path probe
DELAY         = 0.3    # seconds between vendors
MAX_RETRIES   = 0

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

LOGO_EXTS    = {".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
LOGO_RE      = re.compile(r"logo", re.IGNORECASE)
EXT_RANK     = {".svg": 0, ".png": 1, ".webp": 2, ".jpg": 3, ".jpeg": 3, ".gif": 4}
# URLs that look like favicons / tiny icons — skip these
FAVICON_RE   = re.compile(r"(favicon|apple-touch|_\d{2,3}x\d{2,3}|/icon[_\-]?\d|square_\d)", re.IGNORECASE)

COMMON_PATHS = [
    "/logo.svg", "/logo.png", "/logo.jpg", "/logo.webp",
    "/images/logo.svg", "/images/logo.png", "/images/logo.jpg",
    "/img/logo.svg",    "/img/logo.png",    "/img/logo.jpg",
    "/assets/logo.svg", "/assets/logo.png",
    "/static/logo.svg", "/static/logo.png",
    "/wp-content/uploads/logo.png", "/wp-content/uploads/logo.svg",
]


# ── Utilities ─────────────────────────────────────────────────────────────────

def safe_filename(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip()

def get_ext(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    _, ext = os.path.splitext(path)
    return ext.lower()

def abs_url(base: str, href: str) -> str:
    return urllib.parse.urljoin(base, href)

def is_image(url: str) -> bool:
    return get_ext(url) in LOGO_EXTS


# ── Network ───────────────────────────────────────────────────────────────────

def fetch_html(url: str) -> requests.Response | None:
    for attempt in range(MAX_RETRIES + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=FETCH_TIMEOUT,
                             allow_redirects=True)
            if r.status_code == 200:
                return r
            if r.status_code in (403, 429) and attempt == 0:
                time.sleep(1)
        except Exception:
            pass
    return None


def probe_url(url: str) -> str | None:
    """Return url if HEAD returns 200, else None."""
    try:
        r = requests.head(url, headers=HEADERS, timeout=HEAD_TIMEOUT,
                          allow_redirects=True)
        if r.status_code == 200:
            return url
    except Exception:
        pass
    return None


def probe_common_paths_parallel(base: str) -> list[str]:
    urls = [base.rstrip("/") + p for p in COMMON_PATHS]
    found = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for result in ex.map(probe_url, urls):
            if result:
                found.append(result)
    return found


def download_file(url: str, dest: Path) -> bool:
    try:
        r = requests.get(url, headers=HEADERS, timeout=FETCH_TIMEOUT,
                         stream=True, allow_redirects=True)
        if r.status_code != 200:
            return False
        ct = r.headers.get("content-type", "")
        if not any(t in ct for t in ("image", "svg", "octet")):
            if get_ext(url) not in LOGO_EXTS:
                return False
        dest.write_bytes(r.content)
        return True
    except Exception:
        return False


# ── Candidate extraction ──────────────────────────────────────────────────────

def extract_candidates(soup: BeautifulSoup, base: str) -> list[str]:
    seen, result = set(), []

    def add(url):
        u = abs_url(base, url)
        if u not in seen:
            seen.add(u); result.append(u)

    # <img> tags containing "logo" anywhere
    for img in soup.find_all("img"):
        src = img.get("src", "")
        combined = src + img.get("alt", "") + " ".join(img.get("class", [])) + img.get("id", "")
        if LOGO_RE.search(combined) and src:
            add(src)

    # Wrappers with logo in class/id
    for attr in ("class", "id"):
        for wrapper in soup.find_all(attrs={attr: LOGO_RE}):
            for img in wrapper.find_all("img"):
                src = img.get("src", "")
                if src:
                    add(src)

    # OG image
    tag = soup.find("meta", property="og:image")
    if tag and tag.get("content"):
        add(tag["content"])

    # Inline SVG with logo in data-style / id / class / <title>
    for svg in soup.find_all("svg"):
        combined = (
            svg.get("data-style", "") + " " +
            svg.get("id", "") + " " +
            " ".join(svg.get("class", []))
        )
        title_tag = svg.find("title")
        if title_tag:
            combined += " " + title_tag.get_text()
        if LOGO_RE.search(combined):
            # Serialize inline SVG and mark with special prefix
            seen_key = "__inline_svg__" + combined[:40]
            if seen_key not in seen:
                seen.add(seen_key)
                result.append("__inline__:" + str(svg))

    # Favicon / apple-touch-icon (last resort — filtered later)
    for link in soup.find_all("link"):
        rel = " ".join(link.get("rel", []))
        if "icon" in rel.lower():
            href = link.get("href", "")
            if href:
                add(href)

    return result


def pick_best(candidates: list[str]) -> str | None:
    # Inline SVGs get top priority
    for c in candidates:
        if c.startswith("__inline__:"):
            return c

    # Filter favicons and pick best image URL
    valid = [u for u in candidates if is_image(u) and not FAVICON_RE.search(u)]
    if not valid:
        # Fallback: allow favicon-like if nothing else
        valid = [u for u in candidates if is_image(u)]
    if not valid:
        return None

    def score(url: str):
        ext   = get_ext(url)
        rank  = EXT_RANK.get(ext, 5)
        bonus = 0 if LOGO_RE.search(url) else 1
        return (rank, bonus)

    return min(valid, key=score)


# ── Per-vendor ────────────────────────────────────────────────────────────────

def collect_logo(vendor_name: str, website: str) -> tuple[bool, str]:
    base = website.rstrip("/")

    r = fetch_html(base)
    if not r:
        return False, f"Cannot fetch {base}"

    soup  = BeautifulSoup(r.text, "lxml")
    cands = extract_candidates(soup, base)

    # Only probe common paths if HTML parsing found no non-favicon image candidates
    good_cands = [u for u in cands
                  if (is_image(u) and not FAVICON_RE.search(u))
                  or u.startswith("__inline__:")]
    if not good_cands:
        cands += probe_common_paths_parallel(base)

    logo_url = pick_best(cands)
    if not logo_url:
        return False, "No logo found"

    # Handle inline SVG
    if logo_url.startswith("__inline__:"):
        svg_content = logo_url[len("__inline__:"):]
        fname = safe_filename(vendor_name) + ".svg"
        dest  = OUTPUT_DIR / fname
        try:
            dest.write_text(svg_content, encoding="utf-8")
            return True, f"Saved {fname} (inline SVG)"
        except Exception as e:
            return False, f"Inline SVG save failed: {e}"

    ext   = get_ext(logo_url) or ".png"
    fname = safe_filename(vendor_name) + ext
    dest  = OUTPUT_DIR / fname

    if download_file(logo_url, dest):
        return True, f"Saved {fname} <- {logo_url}"
    return False, f"Download failed: {logo_url}"


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    OUTPUT_DIR.mkdir(exist_ok=True)

    wb   = openpyxl.load_workbook(EXCEL_FILE)
    rows = list(wb.active.iter_rows(min_row=2, values_only=True))
    total, success, failed = len(rows), 0, []

    print(f"Starting logo collection for {total} vendors ...\n", flush=True)

    with open(LOG_FILE, "w", encoding="utf-8", errors="replace") as log:
        for i, row in enumerate(rows, 1):
            vendor_name = str(row[0]).strip() if row[0] else ""
            website     = str(row[1]).strip() if row[1] else ""

            if not vendor_name or not website or website.lower() in ("none", ""):
                msg  = f"[{i:03d}/{total}] SKIP  {vendor_name!r} — no website"
                print(msg, flush=True); log.write(msg + "\n"); log.flush()
                continue

            print(f"[{i:03d}/{total}] {vendor_name}", flush=True)
            ok, msg = collect_logo(vendor_name, website)
            status  = "OK  " if ok else "FAIL"
            line    = f"[{i:03d}/{total}] {status}  {vendor_name}  |  {msg}"
            print(f"        {msg}", flush=True)
            log.write(line + "\n"); log.flush()

            if ok:
                success += 1
            else:
                failed.append((vendor_name, website, msg))

            time.sleep(DELAY)

    # Summary
    print(f"\n{'='*60}", flush=True)
    print(f"Done.  {success}/{total} logos collected.  Log: {LOG_FILE}", flush=True)

    if failed:
        print(f"\nFailed ({len(failed)}):", flush=True)
        for name, site, reason in failed:
            print(f"  - {name} ({site})  => {reason}", flush=True)

    # Save failed list
    fw = openpyxl.Workbook()
    fs = fw.active
    fs.append(["Vendor Name", "Vendor Website", "Reason"])
    for name, site, reason in failed:
        fs.append([name, site, reason])
    fw.save("logo_failed.xlsx")
    print(f"Failed list saved to: logo_failed.xlsx", flush=True)


if __name__ == "__main__":
    main()
