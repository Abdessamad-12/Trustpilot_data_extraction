# 🕷️ Trustpilot Data Extraction Engine

A production-grade Python scraper that extracts reviews from Trustpilot and stores them in structured CSV files — with dual parsing (JSON + HTML fallback), respectful crawl delays, batch mode, and summary exports.

---

## 🗺️ Architecture
 
<p align="center">
  <img src="image.png" alt="Trustpilot Scraper Architecture" width="100%"/>
</p>
 
---

## 📁 Project Structure

```
trustpilot_scraper/
├── scraper.py          ← main extraction engine
├── requirements.txt    ← dependencies
├── companies.txt       ← batch input (one domain per line)
├── output/             ← generated CSV files land here
│   ├── reviews.csv
│   └── reviews_summary.csv
└── README.md
```

---

## ⚙️ Installation

```bash
# 1. Clone or download the project
# 2. Create a virtual environment (recommended)
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt
```

---

## 🚀 Usage

### Single Company
```bash
python scraper.py --company amazon.com --pages 5
```

### Custom Output Path
```bash
python scraper.py --company apple.com --pages 10 --output data/apple_reviews.csv
```

### Batch Mode (multiple companies)
```bash
python scraper.py --config companies.txt --pages 3
```

### All Options
```
--company   -c    Company domain (e.g. amazon.com)
--config          Text file with one company per line
--pages     -p    Number of pages to scrape (default: 5; ~20 reviews/page)
--output    -o    Output CSV file path (default: output/reviews.csv)
--delay-min       Min seconds between requests (default: 1.5)
--delay-max       Max seconds between requests (default: 4.0)
--verbose   -v    Enable debug logging
```

---

## 📊 Output CSV Schema

| Column | Description |
|---|---|
| `company` | Domain scraped (e.g. amazon.com) |
| `review_id` | Unique Trustpilot review ID |
| `reviewer_name` | Display name of reviewer |
| `reviewer_country` | Country code (e.g. GB, US) |
| `reviewer_total_reviews` | Total reviews that user has written |
| `rating` | Star rating 1–5 |
| `rating_label` | Excellent / Great / Average / Poor / Bad |
| `title` | Review headline |
| `body` | Full review text |
| `review_date` | ISO 8601 publish date |
| `experience_date` | Date of the actual experience |
| `verified_purchase` | True if Trustpilot-verified order |
| `helpful_votes` | Upvotes on the review |
| `reply_from_company` | Company's reply text (if any) |
| `reply_date` | Date company replied |
| `page_scraped` | Which page number this came from |
| `scraped_at` | UTC timestamp of extraction |

A `_summary.csv` is also auto-generated with rating distribution, top countries, and aggregate stats.

---

## 🔧 How It Works

```
          ┌─────────────────────────────────────┐
          │         TrustpilotScraper            │
          │                                     │
  URL ──► │  1. Fetch HTML (rotating UA + sleep) │
          │  2. Parse __NEXT_DATA__ JSON  ◄─ fast│
          │     └─ fallback: HTML card parser    │
          │  3. Validate & map → Review dataclass│
          └──────────────┬──────────────────────┘
                         │
          ┌──────────────▼──────────────────────┐
          │           CSVExporter               │
          │  reviews.csv + reviews_summary.csv  │
          └─────────────────────────────────────┘
```

**Dual-parser strategy:**
- **Primary:** Extracts Trustpilot's embedded `__NEXT_DATA__` JSON — fast, structured, reliable.
- **Fallback:** Full HTML card parsing with multiple CSS selector strategies — resilient to layout changes.

---

## ⚠️ Ethical & Legal Notes

- This scraper uses **respectful crawl delays** (1.5–4s) to avoid server strain.
- Review Trustpilot's [Terms of Service](https://legal.trustpilot.com/end-user-terms-and-conditions) before scraping at scale.
- For commercial or high-volume use, consider [Trustpilot's official API](https://developers.trustpilot.com/).
- Do **not** use this to scrape personal data in violation of GDPR or other privacy laws.

---

## 💡 Tips

- Each page contains ~20 reviews. `--pages 5` = ~100 reviews.
- Use `--verbose` to debug selector mismatches when Trustpilot updates their HTML.
- Combine with `pandas` for quick analysis:
  ```python
  import pandas as pd
  df = pd.read_csv("output/reviews.csv")
  print(df.groupby("rating")["rating"].count())
  print(df[df["verified_purchase"] == True].shape[0], "verified reviews")
  ```