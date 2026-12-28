#!/usr/bin/env python3
"""
IPO WAALA fully-automatic data scraper (free, defensive, stdlib only).

Primary source: iposaathi.com/gmp/ — one table covering Mainboard + SME,
Open / Upcoming / Closed / Recently listed, with price band, total
subscription, GMP and open/close dates. Each IPO's detail page adds lot
size, issue size, listing date, QIB/NII/Retail subscription break-up and,
after listing, the actual listing price/gain.

What is automated:
- New IPOs appearing in the table are added automatically.
- Existing IPOs get fresh GMP, subscription (total + QIB/NII/Retail),
  price band, dates, lot size, issue size and status on every run.
- Status moves upcoming -> live -> closed -> listed from the source
  sections; listed IPOs get actual listing price/gain filled in.

Design rules:
- Never crash: every fetch/parse is wrapped, failures are logged/skipped.
- Never destroy good data: fields are only overwritten with parsed values;
  if the primary source is unreachable, existing data is kept (fallback
  sources still refresh GMP/subscription for known IPOs).
- Curated fields (sector, note) are preserved for existing IPOs.
- Listed IPOs keep their pre-listing GMP frozen (prediction tracker
  integrity); only listing price/gain are filled once available.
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
PRIMARY = "https://iposaathi.com/gmp/"
FALLBACKS = [
    "https://www.investorgain.com/report/live-ipo-gmp/331/",
    "https://www.chittorgarh.com/ipo/ipo_dashboard.asp",
]
MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def strip_html(html):
    html = re.sub(r"(?is)<style.*?</style>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    text = text.replace("&amp;", "&").replace("&#8377;", "₹")
    return re.sub(r"\s+", " ", text)


def parse_date(s):
    m = re.match(r"(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})", s.strip())
    if not m:
        return None
    return f"{m.group(3)}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"


def name_key(name):
    words = [w for w in re.findall(r"[A-Za-z]+", name.lower())
             if w not in {"limited", "ltd", "india", "the", "ipo"}]
    return " ".join(words[:2])


ROW_RE = re.compile(
    r"(?P<name>[A-Z][A-Za-z0-9&().\- ]+?) IPO "
    r"₹(?P<low>[\d,]+)(?:\s*–\s*₹(?P<high>[\d,]+))? "
    r"(?:(?P<sub>\d+(?:\.\d+)?)x|N/A) "
    r"(?:₹(?P<gmp>-?\d+(?:\.\d+)?) \((?P<pct>-?\d+(?:\.\d+)?)%\)|N/A)"
    r"(?: N/A)? "
    r"(?P<open>\d{1,2} [A-Z][a-z]{2} \d{4}) (?P<close>\d{1,2} [A-Z][a-z]{2} \d{4})")

SECTIONS = [
    ("Mainboard IPO GMP Open now", "Mainboard", "live"),
    ("Upcoming IPO Price band Subscribed GMP Since yesterday Opens Closes Oswal", "Mainboard", "upcoming"),
    ("Closed, waiting to list", None, "closed"),
    ("Recently listed", None, "listed"),
]


def parse_primary(raw):
    """Return list of row dicts from the iposaathi GMP table."""
    text = strip_html(raw)
    slugs = {}
    for slug, label in re.findall(r'href="(/ipo/[^"]+/)"[^>]*>([^<]+) IPO<', raw):
        slugs[name_key(label)] = slug
    # Split into Mainboard / SME halves, then by status headings.
    sme_at = text.find("SME IPO GMP Open now")
    halves = [(text[:sme_at] if sme_at > 0 else text, "Mainboard"),
              (text[sme_at:] if sme_at > 0 else "", "SME")]
    rows = []
    headings = [("Open now", "live"), ("Upcoming", "upcoming"),
                ("Closed, waiting to list", "closed"), ("Recently listed", "listed")]
    for half, typ in halves:
        if not half:
            continue
        marks = []
        for head, status in headings:
            for m in re.finditer(re.escape(head), half):
                marks.append((m.start(), status))
        marks.sort()
        for i, (pos, status) in enumerate(marks):
            seg = half[pos: marks[i + 1][0] if i + 1 < len(marks) else len(half)]
            for m in ROW_RE.finditer(seg):
                name = m.group("name").strip()
                # Drop any leading section words accidentally captured.
                name = re.sub(r"^.*?(?:Opens Closes|Closes) ", "", name)
                low = int(m.group("low").replace(",", ""))
                high = int(m.group("high").replace(",", "")) if m.group("high") else low
                rows.append({
                    "name": name, "type": typ, "status": status,
                    "price_low": low, "price_high": high,
                    "sub_total": float(m.group("sub")) if m.group("sub") else None,
                    "gmp": float(m.group("gmp")) if m.group("gmp") else None,
                    "open": parse_date(m.group("open")),
                    "close": parse_date(m.group("close")),
                    "slug": slugs.get(name_key(name)),
                })
    # De-duplicate by name key, keeping the first (freshest section order).
    seen, out = set(), []
    for r in rows:
        k = name_key(r["name"])
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def parse_detail(slug):
    """Lot, issue size, listing date, category subscription, listing gain."""
    out = {}
    try:
        text = strip_html(fetch("https://iposaathi.com" + slug))
    except Exception as e:
        print(f"SKIP detail {slug}: {e}")
        return out
    m = re.search(r"About [A-Z].*? Limited is (.+?) Summarised from", text)
    if not m:
        m = re.search(r"About [^ ]+(?: [^ ]+){0,4} (.+?) Summarised from", text)
    if m:
        out["about"] = m.group(1).strip()[:600]
    m = re.search(r"Lot Size ([\d,]+) shares", text)
    if m:
        out["lot"] = int(m.group(1).replace(",", ""))
    m = re.search(r"Issue Size ₹([\d,]+(?:\.\d+)?) Cr", text)
    if m:
        out["issue_cr"] = round(float(m.group(1).replace(",", "")))
    m = re.search(r"Listing (\d{1,2} [A-Z][a-z]{2} \d{4})", text)
    if m:
        out["listing"] = parse_date(m.group(1))
    for label, field in [("QIB", "sub_qib"), ("NII", "sub_nii"), ("Retail", "sub_retail")]:
        m = re.search(rf"\b{label} [\d,]+(?:\.\d+)? [\d,]+(?:\.\d+)? (\d+(?:\.\d+)?)x", text)
        if m:
            out[field] = float(m.group(1))
    m = re.search(r"listed on \d{1,2} [A-Z][a-z]{2} \d{4} at ₹([\d,]+(?:\.\d+)?) "
                  r"\(([+-]?\d+(?:\.\d+)?)%", text)
    if m:
        out["listing_price"] = float(m.group(1).replace(",", ""))
        out["actual_gain_pct"] = float(m.group(2))
    return out


def chittorgarh_links():
    """Map name_key -> chittorgarh IPO detail URL from both dashboards."""
    links = {}
    for url in ("https://www.chittorgarh.com/ipo/ipo_dashboard.asp",
                "https://www.chittorgarh.com/ipo/ipo_dashboard.asp?a=sme"):
        try:
            raw = fetch(url)
        except Exception as e:
            print(f"SKIP {url}: {e}")
            continue
        for path, label in re.findall(r'href="(/ipo/[a-z0-9\-]+(?:-ipo|-invit)/\d+/)"[^>]*>([^<]+)', raw):
            links.setdefault(name_key(label), "https://www.chittorgarh.com" + path)
    return links


def _nums(s):
    return [float(x.replace(",", "")) for x in re.findall(r"-?[\d,]+(?:\.\d+)?", s)]


def parse_chittorgarh(url):
    """Financials, quota %, strengths, fresh/OFS split. Static per IPO."""
    out = {}
    try:
        text = strip_html(fetch(url))
    except Exception as e:
        print(f"SKIP chittorgarh {url}: {e}")
        return out
    text = text.replace("&rsquo;", "'").replace("&nbsp;", " ").replace("&minus;", "-")
    m = re.search(r"Period Ended ((?:\d{1,2} [A-Z][a-z]{2} \d{4} ?)+)Assets", text)
    if m:
        raw_periods = re.findall(r"\d{1,2} ([A-Z][a-z]{2}) (\d{4})", m.group(1))
        periods = [f"FY{y[2:]}" if mon == "Mar" else f"H1 FY{str(int(y)+1)[2:]}"
                   for mon, y in raw_periods]
        seg = text[m.end(): m.end() + 1200]
        fin = {"periods": periods}
        for label, field in [("Total Income", "revenue"), ("Profit After Tax", "pat"),
                             ("EBITDA", "ebitda"), ("Total Borrowing", "borrowing"),
                             ("NET Worth", "net_worth")]:
            mm = re.search(rf"{label} (-?[\d,]+(?:\.\d+)?(?: -?[\d,]+(?:\.\d+)?){{2,3}})", seg)
            if mm:
                fin[field] = _nums(mm.group(1))[:len(periods)]
        if fin.get("revenue"):
            # Source lists newest first; store oldest -> newest for charts.
            for k in list(fin):
                fin[k] = list(reversed(fin[k]))
            out["financials"] = fin
    for label, field in [("QIB", "quota_qib_pct"), ("NII", "quota_nii_pct"),
                         ("RII", "quota_retail_pct")]:
        m = re.search(rf"\((\d+(?:\.\d+)?)%\) (?:are )?allocated to {label}\b", text)
        if m:
            out[field] = float(m.group(1))
    m = re.search(r"Competitive Strengths (.+?)(?:\+ Read More|Issue Reservation)", text)
    if m:
        parts = [p.strip() for p in m.group(1).split(". ") if len(p.strip()) > 12]
        if parts:
            out["strengths"] = [p.rstrip(".") for p in parts[:3]]
    m = re.search(r"fresh issue of [\d.]+ crore shares aggregating to ₹ ?([\d,]+(?:\.\d+)?) crores", text, re.I)
    if m:
        out["fresh_cr"] = round(float(m.group(1).replace(",", "")))
    m = re.search(r"offer for sale of [\d.]+ crore shares aggregating to ₹ ?([\d,]+(?:\.\d+)?) crores", text, re.I)
    if m:
        out["ofs_cr"] = round(float(m.group(1).replace(",", "")))
    m = (re.search(r"IPO Registrar ([A-Z][A-Za-z& ().]+?(?:Pvt\.Ltd\.|Ltd\.|Limited))", text)
         or re.search(r"([A-Z][A-Za-z& ().]+?(?:Pvt\.Ltd\.|Ltd\.|Limited)) is the registrar", text))
    if m:
        out["registrar"] = m.group(1).strip().split(" and ")[-1]
    m = re.search(r"Market Cap ₹ ?([\d,]+(?:\.\d+)?) Cr", text)
    if m:
        out["market_cap_cr"] = round(float(m.group(1).replace(",", "")))
    return out



def fetch_gmp_info():
    """Dusra GMP source (ipoinfo) — iposaathi ka GMP aksar purana reh jata hai."""
    out = {}
    try:
        text = strip_html(fetch("https://www.ipoinfo.ai/ipo-gmp"))
        for m in re.finditer(r"([A-Z][A-Za-z&]+(?: [A-Z][A-Za-z&]+){0,4}) IPO (?:Open|Upcoming|Closed|Listed) \+?₹(-?\d+(?:\.\d+)?) \(", text):
            out[name_key(m.group(1).strip())] = float(m.group(2))
    except Exception as e:
        print(f"SKIP ipoinfo GMP: {e}")
    return out

def positives_negatives(ipo):
    """2-3 positives / negatives derived transparently from the numbers."""
    pos, neg = [], []
    fin = ipo.get("financials") or {}
    rev, pat = fin.get("revenue") or [], fin.get("pat") or []
    periods = fin.get("periods") or []
    full = [idx for idx, p in enumerate(periods) if p.startswith("FY")]
    li = full[-1] if full else (len(rev) - 1 if rev else None)  # latest full FY
    if li is not None and li >= 1 and len(rev) > li and rev[li - 1] > 0:
        growth = (rev[li] - rev[li - 1]) / rev[li - 1] * 100
        if growth >= 20:
            pos.append(f"Revenue tezi se badha hai — pichhle saal se +{growth:.0f}%")
        elif growth < 0:
            neg.append(f"Revenue gira hai — pichhle saal se {growth:.0f}%")
    if li is not None and len(pat) > li:
        if pat[li] > 0 and rev and rev[li] > 0:
            margin = pat[li] / rev[li] * 100
            if margin >= 15:
                pos.append(f"Profit margin majboot hai — PAT margin {margin:.0f}%")
            elif margin < 5:
                neg.append(f"Profit margin patla hai — PAT margin sirf {margin:.1f}%")
        elif pat[li] <= 0:
            neg.append("Company abhi loss mein hai (PAT negative)")
    if li is not None and li >= 1 and len(pat) > li and pat[li - 1] > 0 and pat[li] > pat[li - 1] * 1.3:
        pos.append("Profit (PAT) mein tez growth hai")
    bor, nw = fin.get("borrowing") or [], fin.get("net_worth") or []
    if bor and nw and nw[-1] > 0 and bor[-1] / nw[-1] > 1:
        neg.append(f"Karza zyada hai — borrowing net worth ka {bor[-1]/nw[-1]:.1f}x")
    if ipo.get("ofs_cr") and ipo.get("issue_cr") and ipo["ofs_cr"] / ipo["issue_cr"] > 0.5:
        neg.append(f"Issue ka bada hissa OFS hai (₹{ipo['ofs_cr']} Cr) — paisa company ko nahi jayega")
    if ipo.get("fresh_cr") and ipo.get("issue_cr") and ipo["fresh_cr"] / ipo["issue_cr"] >= 0.7:
        pos.append("Issue ka zyada hissa fresh hai — paisa company ki growth mein lagega")
    for s in ipo.get("strengths") or []:
        if len(pos) >= 3:
            break
        pos.append(s)
    if ipo.get("status") in ("live", "closed"):
        if ipo.get("sub_qib") is not None and ipo["sub_qib"] >= 5:
            pos.append(f"QIB demand majboot hai — {ipo['sub_qib']}x subscribed")
        elif ipo.get("sub_qib") == 0:
            neg.append("QIB response abhi tak zero hai")
    return pos[:3], neg[:3]


def find_numbers_near(text, key):
    """Fallback matcher for investorgain/chittorgarh style pages."""
    out = {}
    idx = text.lower().find(key)
    if idx < 0:
        return out
    window = text[idx: idx + 900]
    m = re.search(r"(\d+(?:\.\d+)?)x\s+\d+\s+₹", window)
    if m:
        out["sub_total"] = float(m.group(1))
    return out


def main():
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"Cannot read {DATA}: {e}", file=sys.stderr)
        return 1
    ipos = data.get("ipos", [])
    by_key = {name_key(i["name"]): i for i in ipos}
    changed = 0

    def set_field(ipo, field, value):
        nonlocal changed
        if value is None:
            return
        if ipo.get(field) != value:
            print(f"UPDATE {ipo['name']}: {field} {ipo.get(field)} -> {value}")
            ipo[field] = value
            changed += 1

    rows = []
    try:
        rows = parse_primary(fetch(PRIMARY))
        print(f"OK   {PRIMARY} ({len(rows)} IPOs parsed)")
    except Exception as e:
        print(f"SKIP {PRIMARY}: {e}")

    if rows:
        for row in rows:
            key = name_key(row["name"])
            ipo = by_key.get(key)
            is_new = ipo is None
            if is_new:
                ipo = {"name": row["name"], "type": row["type"], "status": row["status"],
                       "sector": "", "note": "", "lot": None, "issue_cr": None,
                       "listing": None, "sub_qib": None, "sub_nii": None,
                       "sub_retail": None, "sub_total": None, "gmp": None}
                ipos.append(ipo)
                by_key[key] = ipo
                changed += 1
                print(f"ADD    {row['name']} ({row['type']}, {row['status']})")
            was_listed = (not is_new) and ipo.get("status") == "listed"
            set_field(ipo, "type", row["type"])
            set_field(ipo, "status", row["status"])
            set_field(ipo, "price_low", row["price_low"])
            set_field(ipo, "price_high", row["price_high"])
            set_field(ipo, "open", row["open"])
            set_field(ipo, "close", row["close"])
            if not was_listed:
                # Freeze pre-listing GMP/subscription once listed.
                set_field(ipo, "gmp", row["gmp"])
                set_field(ipo, "sub_total", row["sub_total"])
            # Detail enrichment: new IPOs, live/upcoming/closed, and listed
            # ones still missing their actual listing gain.
            need_detail = (is_new or row["status"] in ("live", "upcoming", "closed")
                           or ipo.get("actual_gain_pct") is None)
            if need_detail and row.get("slug"):
                detail = parse_detail(row["slug"])
                for field in ("lot", "issue_cr", "listing", "about",
                              "sub_qib", "sub_nii", "sub_retail",
                              "listing_price", "actual_gain_pct"):
                    if field.startswith("sub_") and row["status"] == "upcoming":
                        continue  # no bids yet; zeros would fake an AVOID
                    if field in detail:
                        set_field(ipo, field, detail[field])
        # Static detail (financials/quota/strengths) from Chittorgarh,
        # fetched once per IPO and then kept.
        links = None
        for ipo in ipos:
            if not ipo.get("financials") or not ipo.get("registrar"):
                if links is None:
                    links = chittorgarh_links()
                url = ipo.get("chittorgarh_url") or links.get(name_key(ipo["name"]))
                if url:
                    set_field(ipo, "chittorgarh_url", url)
                    for field, value in parse_chittorgarh(url).items():
                        set_field(ipo, field, value)
            gmp_info = fetch_gmp_info() if 'gmp_info' not in dir() else gmp_info
            g = gmp_info.get(name_key(ipo["name"]))
            if g is not None and ipo.get("status") != "listed":
                set_field(ipo, "gmp", g)
            # Date-based status correction (IST)
            from datetime import datetime
            from zoneinfo import ZoneInfo
            today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
            if ipo.get("status") != "listed" and ipo.get("open") and ipo.get("close"):
                if ipo["open"] <= today_ist <= ipo["close"]:
                    set_field(ipo, "status", "live")
                elif ipo["close"] < today_ist:
                    set_field(ipo, "status", "closed")
                elif ipo["open"] > today_ist:
                    set_field(ipo, "status", "upcoming")
            pos, neg = positives_negatives(ipo)
            if pos:
                set_field(ipo, "positives", pos)
            if neg:
                set_field(ipo, "negatives", neg)
    else:
        # Primary down: at least refresh subscription for known IPOs.
        texts = []
        for url in FALLBACKS:
            try:
                texts.append(strip_html(fetch(url)))
                print(f"OK   {url}")
            except Exception as e:
                print(f"SKIP {url}: {e}")
        for ipo in ipos:
            if ipo.get("status") not in ("live", "closed", "upcoming"):
                continue
            for text in texts:
                found = find_numbers_near(text, name_key(ipo["name"]))
                for field, value in found.items():
                    if 0 <= value <= 1000:
                        set_field(ipo, field, value)
                if found:
                    break

    if changed:
        order = {"live": 0, "upcoming": 1, "closed": 2, "listed": 3}
        ipos.sort(key=lambda i: (order.get(i.get("status"), 9), i.get("close") or ""))
        data["ipos"] = ipos
        data["updated_at"] = datetime.now(IST).isoformat(timespec="seconds")
        data["source_note"] = "Auto-updated by scraper from public IPO trackers. GMP is unofficial."
        DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote {DATA} ({changed} changes, {len(ipos)} IPOs total).")
    else:
        print("No changes; data file unchanged.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
