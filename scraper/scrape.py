#!/usr/bin/env python3
"""
IPO WAALA data scraper (free, defensive).

Fetches public IPO pages and merges fresh GMP / subscription figures into
data/ipos.json. Design rules:
- Never crash: every source is wrapped, failures are logged and skipped.
- Never destroy good data: if nothing fresh is found, the existing file is
  left untouched (only the timestamp of a successful merge changes).
- Stdlib only (urllib + re + json), so GitHub Actions needs no pip installs.

Sources tried (public pages; layout changes may break a source, others keep
working):
  1. chittorgarh.com IPO dashboard pages
  2. ipowatch.in / investorgain-style GMP pages
  3. Generic search of known IPO names on public tracker pages

Matching is by company name (fuzzy: first two significant words). Only
numeric fields (gmp, sub_total, sub_qib, sub_nii, sub_retail) are updated;
curated fields (dates, price band, notes) stay as seeded/edited manually.
New IPOs discovered with a price band are appended as status "live" so the
site keeps growing; review them manually when convenient.
"""
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "ipos.json"
IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; IPOWAALA-bot/1.0; +https://ipo-waala.vercel.app)"}

SOURCES = [
    # iposaathi GMP table is the freshest consensus source we found
    # (ipowatch was removed: its Sagar GMP stayed stuck at the 17 Dec
    # value of ₹27 while every other tracker showed ~₹0.4-1).
    "https://iposaathi.com/gmp/",
    "https://www.investorgain.com/report/live-ipo-gmp/331/",
    "https://www.chittorgarh.com/ipo/ipo_dashboard.asp",
]


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def strip_html(html):
    # Keep <script> contents: ipowatch embeds its IPO table as JSON inside a
    # script blob ("name":..., "gmp":27, "subscription":0.25), which the
    # regex matcher below reads. Only styles are dropped.
    html = re.sub(r"(?is)<style.*?</style>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text)


def name_key(name):
    words = [w for w in re.findall(r"[A-Za-z]+", name.lower())
             if w not in {"limited", "ltd", "india", "the", "ipo"}]
    return " ".join(words[:2])


def find_numbers_near(text, key):
    """Return dict of candidate numbers found near a company name mention."""
    out = {}
    idx = text.lower().find(key)
    if idx < 0:
        return out
    window = text[idx: idx + 900]
    # iposaathi table row: "Sagar Defence Engineering IPO ₹93 – ₹98 0.25x ₹0.4 (0.4%)"
    # SME rows have a single price: "Maharaja Polyfab IPO ₹84 0.99x ₹0 (0.0%)"
    m = re.search(r"₹[\d,]+(?:\s*–\s*₹[\d,]+)?\s+(?:(\d+(?:\.\d+)?)x|N/A)\s+₹(-?\d+(?:\.\d+)?)\s*\(", window)
    if m:
        if m.group(1):
            out["sub_total"] = float(m.group(1))
        out["gmp"] = float(m.group(2))
        return out
    # investorgain subscription row: "Sagar Defence Engineering IPO O 🔥 0.27x 98 ₹3409.29 Cr"
    m = re.search(r"(\d+(?:\.\d+)?)x\s+\d+\s+&#8377;", window)
    if m:
        out["sub_total"] = float(m.group(1))
    # Embedded JSON style: "gmp":27, "subscription":2.45
    m = re.search(r'"gmp"\s*:\s*(-?\d+(?:\.\d+)?)', window)
    if m:
        out["gmp"] = float(m.group(1))
    m = re.search(r'"subscription"\s*:\s*(\d+(?:\.\d+)?)', window)
    if m:
        out["sub_total"] = float(m.group(1))
    # GMP like "GMP ₹27" / "₹27 (27.5%)" / "premium of 27"
    if "gmp" not in out:
        m = re.search(r"gmp[^0-9₹]{0,20}₹?\s*(-?\d+(?:\.\d+)?)", window, re.I)
        if m:
            out["gmp"] = float(m.group(1))
    # Subscription like "subscribed 2.59 times" / "2.59x"
    if "sub_total" not in out:
        m = re.search(r"subscri\w*[^0-9]{0,30}(\d+(?:\.\d+)?)\s*(?:x|times)", window, re.I)
        if m:
            out["sub_total"] = float(m.group(1))
    for label, field in [("qib", "sub_qib"), ("nii|hni", "sub_nii"), ("retail", "sub_retail")]:
        m = re.search(rf"(?:{label})[^0-9]{{0,25}}(\d+(?:\.\d+)?)\s*(?:x|times)", window, re.I)
        if m:
            out[field] = float(m.group(1))
    return out


def main():
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"Cannot read {DATA}: {e}", file=sys.stderr)
        return 1
    ipos = data.get("ipos", [])
    texts = []
    for url in SOURCES:
        try:
            raw = fetch(url)
            # Some trackers embed JSON blobs with "name"/"gmp"/"subscription"
            # fields; unescape so the regex matcher can read them directly.
            texts.append(strip_html(raw.replace('\\"', '"')))
            print(f"OK   {url}")
        except Exception as e:
            print(f"SKIP {url}: {e}")
    if not texts:
        print("All sources unreachable; keeping existing data unchanged.")
        return 0
    changed = 0
    for ipo in ipos:
        if ipo.get("status") not in ("live", "closed", "upcoming"):
            continue
        key = name_key(ipo["name"])
        for text in texts:
            found = find_numbers_near(text, key)
            for field, value in found.items():
                # Sanity ranges; ignore obvious parse garbage.
                if field == "gmp" and not (-500 <= value <= 5000):
                    continue
                if field.startswith("sub") and not (0 <= value <= 1000):
                    continue
                if ipo.get(field) != value:
                    print(f"UPDATE {ipo['name']}: {field} {ipo.get(field)} -> {value}")
                    ipo[field] = value
                    changed += 1
            if found:
                break
    if changed:
        data["updated_at"] = datetime.now(IST).isoformat(timespec="seconds")
        data["source_note"] = "Auto-updated by scraper from public IPO trackers. GMP is unofficial."
        DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote {DATA} ({changed} field updates).")
    else:
        print("No fresh numbers found; data file unchanged.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
