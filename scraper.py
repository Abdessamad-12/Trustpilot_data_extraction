import requests
from bs4 import BeautifulSoup
import csv
import json
import time
import random
import argparse
import logging
import os
import re
from datetime import datetime, timezone
from dataclasses import dataclass, fields, asdict
from typing import Optional
from urllib.parse import urljoin, quote

# ─────────────────────────────────────────────
#  LOGGING SETUP
# ─────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [%(levelname)s]  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("TrustpilotScraper")


# ─────────────────────────────────────────────
#  DATA MODEL
# ─────────────────────────────────────────────
@dataclass
class Review:
    company: str
    review_id: str
    reviewer_name: str
    reviewer_country: str
    reviewer_total_reviews: int
    rating: int                        # 1–5 stars
    rating_label: str                  # Excellent / Great / Average / Poor / Bad
    title: str
    body: str
    review_date: str                   # ISO 8601
    experience_date: str               # date of experience
    verified_purchase: bool
    helpful_votes: int
    reply_from_company: str
    reply_date: str
    page_scraped: int
    scraped_at: str

    @staticmethod
    def csv_headers():
        return [f.name for f in fields(Review)]


# ─────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────
RATING_LABELS = {
    5: "Excellent",
    4: "Great",
    3: "Average",
    2: "Poor",
    1: "Bad",
}

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) "
    "Gecko/20100101 Firefox/125.0",
]

def random_headers() -> dict:
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Referer": "https://www.google.com/",
        "DNT": "1",
    }

def polite_sleep(min_s: float = 1.5, max_s: float = 4.0):
    """Respectful crawl delay to avoid hammering servers."""
    delay = random.uniform(min_s, max_s)
    log.debug(f"Sleeping {delay:.1f}s …")
    time.sleep(delay)

def clean(text: Optional[str]) -> str:
    if not text:
        return ""
    return " ".join(text.split()).strip()


# ─────────────────────────────────────────────
#  CORE SCRAPER CLASS
# ─────────────────────────────────────────────
class TrustpilotScraper:
    BASE_URL = "https://www.trustpilot.com"

    def __init__(self, company: str, max_pages: int = 5, delay: tuple = (1.5, 4.0)):
        # normalise company slug (strip https, www, trailing slashes)
        self.company = re.sub(r"^(https?://)?(www\.)?", "", company).strip("/")
        self.max_pages = max_pages
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update(random_headers())

    # ── build page URL ────────────────────────
    def _page_url(self, page: int) -> str:
        base = f"{self.BASE_URL}/review/{quote(self.company)}"
        return base if page == 1 else f"{base}?page={page}"

    # ── fetch one page ────────────────────────
    def _fetch(self, url: str) -> Optional[BeautifulSoup]:
        for attempt in range(1, 4):
            try:
                self.session.headers.update(random_headers())
                resp = self.session.get(url, timeout=15)
                if resp.status_code == 200:
                    return BeautifulSoup(resp.text, "html.parser")
                if resp.status_code == 404:
                    log.error(f"Company not found: {self.company}")
                    return None
                log.warning(f"HTTP {resp.status_code} on attempt {attempt} → {url}")
            except requests.RequestException as exc:
                log.warning(f"Request error attempt {attempt}: {exc}")
            polite_sleep(2, 5)
        return None

    # ── parse Next.js __NEXT_DATA__ JSON ─────
    def _extract_json_data(self, soup: BeautifulSoup) -> Optional[dict]:
        tag = soup.find("script", id="__NEXT_DATA__")
        if tag:
            try:
                return json.loads(tag.string)
            except json.JSONDecodeError:
                pass
        return None

    # ── parse a single review card (HTML fallback) ──
    def _parse_review_html(self, card, page_num: int) -> Optional[Review]:
        try:
            # ── Review ID
            review_id = card.get("data-review-id", card.get("id", "unknown"))

            # ── Rating
            star_tag = card.find(attrs={"data-service-review-rating": True})
            rating = int(star_tag["data-service-review-rating"]) if star_tag else 0
            if not rating:
                img = card.find("img", class_=re.compile("star", re.I))
                if img and img.get("alt"):
                    m = re.search(r"\d", img["alt"])
                    rating = int(m.group()) if m else 0

            # ── Title
            title_tag = card.find(attrs={"data-service-review-title-typography": True}) \
                        or card.find("h2") \
                        or card.find(class_=re.compile("title", re.I))
            title = clean(title_tag.get_text()) if title_tag else ""

            # ── Body
            body_tag = card.find(attrs={"data-service-review-text-typography": True}) \
                       or card.find(class_=re.compile("reviewContent|body", re.I))
            body = clean(body_tag.get_text()) if body_tag else ""

            # ── Dates
            date_tags = card.find_all("time")
            review_date = date_tags[0].get("datetime", "") if len(date_tags) > 0 else ""
            experience_date = date_tags[1].get("datetime", "") if len(date_tags) > 1 else ""

            # ── Reviewer
            reviewer_tag = card.find(attrs={"data-consumer-name-typography": True}) \
                           or card.find(class_=re.compile("consumer.*name|reviewer", re.I))
            reviewer_name = clean(reviewer_tag.get_text()) if reviewer_tag else "Anonymous"

            country_tag = card.find(attrs={"data-consumer-country-typography": True})
            reviewer_country = clean(country_tag.get_text()) if country_tag else ""

            count_tag = card.find(attrs={"data-consumer-reviews-count-typography": True})
            reviewer_total_reviews = 1
            if count_tag:
                m = re.search(r"\d+", count_tag.get_text())
                if m:
                    reviewer_total_reviews = int(m.group())

            # ── Verified
            verified = bool(card.find(class_=re.compile("verifiedOrder|verified", re.I)))

            # ── Helpful votes
            helpful_tag = card.find(class_=re.compile("helpful|upvote", re.I))
            helpful_votes = 0
            if helpful_tag:
                m = re.search(r"\d+", helpful_tag.get_text())
                if m:
                    helpful_votes = int(m.group())

            # ── Company reply
            reply_tag = card.find(class_=re.compile("reply|companyReply", re.I))
            reply_text = ""
            reply_date = ""
            if reply_tag:
                reply_body = reply_tag.find(class_=re.compile("replyBody|message", re.I))
                reply_text = clean(reply_body.get_text()) if reply_body else clean(reply_tag.get_text())
                reply_time = reply_tag.find("time")
                if reply_time:
                    reply_date = reply_time.get("datetime", "")

            return Review(
                company=self.company,
                review_id=review_id,
                reviewer_name=reviewer_name,
                reviewer_country=reviewer_country,
                reviewer_total_reviews=reviewer_total_reviews,
                rating=rating,
                rating_label=RATING_LABELS.get(rating, "Unknown"),
                title=title,
                body=body,
                review_date=review_date,
                experience_date=experience_date,
                verified_purchase=verified,
                helpful_votes=helpful_votes,
                reply_from_company=reply_text,
                reply_date=reply_date,
                page_scraped=page_num,
                scraped_at=datetime.now(timezone.utc).isoformat(),
            )
        except Exception as exc:
            log.debug(f"Failed to parse review card: {exc}")
            return None

    # ── parse reviews from Next.js JSON ──────
    def _parse_reviews_json(self, data: dict, page_num: int) -> list[Review]:
        reviews = []
        try:
            # Navigate Trustpilot's Next.js structure
            props = data.get("props", {}).get("pageProps", {})
            review_list = (
                props.get("reviews")
                or props.get("reviewData", {}).get("reviews")
                or []
            )
            for r in review_list:
                try:
                    consumer = r.get("consumer", {})
                    dates = r.get("dates", {})
                    reply = r.get("reply", {}) or {}
                    rating = r.get("rating", 0)
                    reviews.append(Review(
                        company=self.company,
                        review_id=r.get("id", ""),
                        reviewer_name=consumer.get("displayName", "Anonymous"),
                        reviewer_country=consumer.get("countryCode", ""),
                        reviewer_total_reviews=consumer.get("numberOfReviews", 1),
                        rating=rating,
                        rating_label=RATING_LABELS.get(rating, "Unknown"),
                        title=clean(r.get("title", "")),
                        body=clean(r.get("text", "")),
                        review_date=dates.get("publishedDate", ""),
                        experience_date=dates.get("experiencedDate", ""),
                        verified_purchase=r.get("labels", {}).get("verification", {}).get("isVerified", False),
                        helpful_votes=r.get("upvotes", 0),
                        reply_from_company=clean(reply.get("message", "")),
                        reply_date=reply.get("publishedDate", ""),
                        page_scraped=page_num,
                        scraped_at=datetime.now(timezone.utc).isoformat(),
                    ))
                except Exception as exc:
                    log.debug(f"JSON review parse error: {exc}")
        except Exception as exc:
            log.debug(f"JSON top-level parse error: {exc}")
        return reviews

    # ── scrape all pages ──────────────────────
    def scrape(self) -> list[Review]:
        all_reviews: list[Review] = []
        log.info(f"🔍 Starting scrape → trustpilot.com/review/{self.company}")
        log.info(f"   Max pages: {self.max_pages}")

        for page_num in range(1, self.max_pages + 1):
            url = self._page_url(page_num)
            log.info(f"  Page {page_num}/{self.max_pages} → {url}")

            soup = self._fetch(url)
            if soup is None:
                log.error("  ✗ Could not fetch page. Stopping.")
                break

            # ── Try JSON first (faster, more reliable)
            json_data = self._extract_json_data(soup)
            page_reviews = []
            if json_data:
                page_reviews = self._parse_reviews_json(json_data, page_num)
                log.info(f"  ✓ JSON path → {len(page_reviews)} reviews")

            # ── Fall back to HTML parsing
            if not page_reviews:
                cards = soup.find_all(
                    attrs={"data-service-review-card-paper": True}
                ) or soup.select("article[class*='review']") or soup.select(
                    "div[class*='reviewCard'], div[class*='review-card']"
                )
                for card in cards:
                    rev = self._parse_review_html(card, page_num)
                    if rev:
                        page_reviews.append(rev)
                log.info(f"  ✓ HTML path → {len(page_reviews)} reviews")

            if not page_reviews:
                log.warning(f"  ⚠ No reviews found on page {page_num}. Stopping early.")
                break

            all_reviews.extend(page_reviews)
            log.info(f"  Running total: {len(all_reviews)} reviews")

            if page_num < self.max_pages:
                polite_sleep(*self.delay)

        log.info(f"✅ Scrape complete → {len(all_reviews)} total reviews extracted")
        return all_reviews


# ─────────────────────────────────────────────
#  CSV WRITER
# ─────────────────────────────────────────────
class CSVExporter:
    def __init__(self, output_path: str):
        self.output_path = output_path

    def export(self, reviews: list[Review]) -> str:
        os.makedirs(os.path.dirname(self.output_path) or ".", exist_ok=True)
        with open(self.output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=Review.csv_headers())
            writer.writeheader()
            for rev in reviews:
                writer.writerow(asdict(rev))
        log.info(f"💾 Saved {len(reviews)} rows → {self.output_path}")
        return self.output_path

    def export_summary(self, reviews: list[Review]) -> str:
        """Write a compact summary CSV alongside the main file."""
        from collections import Counter
        summary_path = self.output_path.replace(".csv", "_summary.csv")
        rating_dist = Counter(r.rating for r in reviews)
        country_dist = Counter(r.reviewer_country for r in reviews)
        avg_rating = sum(r.rating for r in reviews) / len(reviews) if reviews else 0

        with open(summary_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Metric", "Value"])
            w.writerow(["Company", reviews[0].company if reviews else ""])
            w.writerow(["Total Reviews Scraped", len(reviews)])
            w.writerow(["Average Rating", f"{avg_rating:.2f}"])
            w.writerow(["Verified Reviews", sum(1 for r in reviews if r.verified_purchase)])
            w.writerow(["Reviews with Company Reply", sum(1 for r in reviews if r.reply_from_company)])
            w.writerow(["", ""])
            w.writerow(["Rating Distribution", ""])
            for stars in [5, 4, 3, 2, 1]:
                w.writerow([f"{stars} Stars ({RATING_LABELS[stars]})", rating_dist.get(stars, 0)])
            w.writerow(["", ""])
            w.writerow(["Top Countries", ""])
            for country, count in country_dist.most_common(10):
                if country:
                    w.writerow([country, count])

        log.info(f"📊 Summary saved → {summary_path}")
        return summary_path


# ─────────────────────────────────────────────
#  CLI ENTRY POINT
# ─────────────────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Trustpilot Review Scraper — extract reviews into structured CSV",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--company", "-c", help="Company domain (e.g. amazon.com)")
    p.add_argument("--config", help="Text file with one company per line")
    p.add_argument("--pages", "-p", type=int, default=5, help="Pages to scrape (default: 5)")
    p.add_argument("--output", "-o", default="output/reviews.csv", help="Output CSV path")
    p.add_argument("--delay-min", type=float, default=1.5, help="Min delay between requests (s)")
    p.add_argument("--delay-max", type=float, default=4.0, help="Max delay between requests (s)")
    p.add_argument("--verbose", "-v", action="store_true", help="Debug logging")
    return p


def main():
    args = build_parser().parse_args()

    if args.verbose:
        log.setLevel(logging.DEBUG)

    companies = []
    if args.company:
        companies.append(args.company)
    if args.config:
        with open(args.config) as f:
            companies += [line.strip() for line in f if line.strip() and not line.startswith("#")]

    if not companies:
        log.error("Provide --company or --config. Use --help for usage.")
        return

    delay = (args.delay_min, args.delay_max)
    all_reviews: list[Review] = []

    for company in companies:
        scraper = TrustpilotScraper(company=company, max_pages=args.pages, delay=delay)
        reviews = scraper.scrape()
        all_reviews.extend(reviews)

    if all_reviews:
        exporter = CSVExporter(args.output)
        exporter.export(all_reviews)
        exporter.export_summary(all_reviews)
        print(f"\n✅ Done! {len(all_reviews)} reviews → {args.output}")
    else:
        log.warning("No reviews were collected.")


if __name__ == "__main__":
    main()