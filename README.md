# IPO WAALA — Website

Professional, mobile-friendly IPO website. Static site (no build step), free to host on Vercel, data auto-updates via free GitHub Actions scraping.

## Files
- `index.html` — single-page app (vanilla JS/CSS): Live / Upcoming / Closed / Listed tabs, Mainboard/SME filter, search, subscription + GMP table, IPO calendar, Predicted Listing, Expert Decision (APPLY/AVOID/NEUTRAL), prediction accuracy tracker.
- `data/ipos.json` — all IPO data the site reads. Seeded with real data as of 24 Dec 2026.
- `scraper/scrape.py` — stdlib-only Python scraper; fetches public IPO tracker pages, merges fresh GMP/subscription numbers into `data/ipos.json`, never crashes, never wipes good data.
- `.github/workflows/update.yml` — runs the scraper every 30 min Mon–Fri 10:00–18:00 IST + daily 08:00 IST, commits changes; Vercel auto-redeploys on push.
- `vercel.json` — cache + security headers.

## Prediction formula (transparent, shown on site)
```
Predicted Gain % = (GMP % × 0.75)
  + subscription bonus (≥10x:+5, ≥3x:+3, ≥1x:+1, <0.5x:−3)
  + QIB bonus (≥10x:+4, ≥2x:+2, QIB=0:−4)
Decision: predicted ≥12% & QIB ok → APPLY; predicted ≤2% or QIB=0 → AVOID; else NEUTRAL.
```
No guarantee. Educational only, not SEBI-registered advice. GMP is unofficial.

## Deploy (free) — exact steps
1. Create a free GitHub account (if needed) and a new **public** repo, e.g. `ipo-waala`.
2. Push this folder to the repo (`git init`, `git add .`, `git commit`, `git remote add origin …`, `git push`).
3. Create a free Vercel account (sign in with GitHub), **Add New → Project**, import the repo, framework preset **Other**, no build command, output directory = root. Deploy.
4. In Vercel project → **Settings → Domains**, add `ipowaala.bbroot.com`.
5. At the domain provider (bbroot DNS panel), add the record Vercel shows — for a subdomain it is normally:
   - Type: `CNAME`, Name/Host: `ipowaala`, Value: `cname.vercel-dns.com`
   (Use the exact value Vercel displays; it can differ.)
6. Wait for DNS (minutes to a few hours); Vercel auto-issues HTTPS.
7. GitHub Actions workflow runs automatically once the repo is pushed (check the repo's **Actions** tab; enable workflows if prompted). Each data commit triggers a Vercel redeploy — fully automatic, ₹0.

## Editing data manually
Edit `data/ipos.json` (add IPOs, fix dates/notes, add `listing_price` + `actual_gain_pct` after listing for the accuracy tracker) and push. The scraper only updates numeric GMP/subscription fields for live/closed/upcoming IPOs.

## Local preview
`python3 -m http.server 8000` in this folder, open http://localhost:8000
