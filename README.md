# Logo Collection Agent

Automatically collects vendor logos from websites listed in `Logo.xlsx` and saves them to the `logos/` folder.

## Project Structure

```
LogoCollection/
├── Logo.xlsx               # Input: vendor names + website URLs (146 vendors)
├── logo_collector.py       # Main agent script
├── logos/                  # Output: downloaded logo files
├── logo_collection_log.txt # Per-vendor result log (generated after run)
├── logo_failed.xlsx        # Vendors that failed — for manual follow-up (generated after run)
└── README.md
```

## Requirements

Install dependencies:

```bash
pip install requests beautifulsoup4 openpyxl lxml cairosvg Pillow
```

## Usage

```bash
python -X utf8 logo_collector.py
```

The script processes all vendors from `Logo.xlsx` and saves logos to the `logos/` folder.

## How It Works

For each vendor the agent tries the following strategies in order:

1. **HTML parsing** — finds `<img>` tags with "logo" in `src`, `alt`, `class`, or `id`
2. **Inline SVG extraction** — detects `<svg>` elements with "logo" in `id`, `class`, `data-style`, or `<title>`
3. **OG image** — checks `<meta property="og:image">`
4. **Common path probing** — tests 16 well-known logo paths (e.g. `/logo.svg`, `/images/logo.png`) in parallel using threads — only used when HTML parsing finds nothing useful
5. **Favicon fallback** — last resort if no other logo is found

Logo format priority: **SVG > PNG > WebP > JPG**

Favicons and small square icons are automatically filtered out.

## Input File Format

`Logo.xlsx` must have the following columns:

| Column A    | Column B        |
|-------------|-----------------|
| Vendor Name | Vendor Website  |
| Lemieux et Cie | https://lemieuxetcie.com/ |
| ...         | ...             |

Row 1 is treated as a header and skipped.

## Output

- **`logos/`** — logo files named after the vendor (e.g. `Lemieux et Cie.png`)
- **`logo_collection_log.txt`** — full log with status, vendor name, and source URL for every entry
- **`logo_failed.xlsx`** — list of vendors that could not be collected, with failure reason

## Last Run Results (2026-05-20)

| Result | Count |
|--------|-------|
| Logos collected | 123 / 146 |
| Failed | 22 |
| Skipped (no URL) | 1 |

### Common Failure Reasons

| Reason | Examples |
|--------|---------|
| Site blocks automated requests | Rejuvenation, Schumacher, Fabricut, Safavieh, Zuo |
| JavaScript-rendered site (no HTML logo) | Universal, A. Rudin, Casella |
| Download error / favicon selected | Collier Webb, EQ3, Ethnicraft |

Failed vendors are saved to `logo_failed.xlsx` for manual follow-up.

## Configuration

Key settings at the top of `logo_collector.py`:

| Variable | Default | Description |
|----------|---------|-------------|
| `FETCH_TIMEOUT` | `10` | Seconds to wait for homepage fetch |
| `HEAD_TIMEOUT` | `3` | Seconds per common-path probe |
| `DELAY` | `0.3` | Seconds between vendors |
| `MAX_RETRIES` | `0` | Retries on failed fetch |
