"""CLI runner to execute and schedule the Automated Web Crawler.

Usage:
  # Quick discovery dry-run on NTA JEE:
  python scripts/run_web_crawler.py --portals nta_jee --max-resources 5 --dry-run

  # Full download & S3/Supabase ingestion:
  python scripts/run_web_crawler.py --portals nta_jee upsc_cse --download

  # Scheduled recurring execution:
  python scripts/run_web_crawler.py --portals nta_jee --schedule-hours 24
"""

import argparse
import asyncio
import json
import logging
from pathlib import Path
import sys
import time

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.logging import get_logger
from app.ingestion.crawler.adapters import PORTAL_ADAPTERS
from app.ingestion.crawler.crawler_service import AutomatedWebCrawlerService
from app.ingestion.crawler.schemas import CrawlJobRequest

logger = get_logger("sepp.crawler.cli")


async def run_crawler_cli(args: argparse.Namespace) -> int:
    service = AutomatedWebCrawlerService()
    req = CrawlJobRequest(
        portals=args.portals,
        years=args.years,
        max_resources_per_portal=args.max_resources,
        download_files=not args.dry_run,
        trigger_ingestion=args.ingest,
        dry_run=args.dry_run,
    )

    print(f"\n=======================================================")
    print(f"SEPP Automated Web Crawler & Ingestion Module")
    print(f"Target Portals: {req.portals}")
    print(f"Mode: {'DRY RUN (Discovery Only)' if req.dry_run else 'DOWNLOAD & INGEST'}")
    print(f"Max Per Portal: {req.max_resources_per_portal}")
    print(f"=======================================================\n")

    summary = await service.execute_crawl_job(req)

    print("\n--- CRAWL EXECUTION RESULTS ---")
    print(f"Job ID:               {summary.job_id}")
    print(f"Status:               {summary.status.value}")
    print(f"Total Discovered:     {summary.total_discovered}")
    print(f"Total Downloaded:     {summary.total_downloaded}")
    print(f"Duplicates Skipped:   {summary.total_duplicates_skipped}")
    print(f"Total Failed:         {summary.total_failed}")
    print(f"Total Ingested:       {summary.total_ingested}")
    if summary.errors:
        print(f"Errors ({len(summary.errors)}): {summary.errors}")

    print("\nSample Discovered Resources:")
    for idx, res in enumerate(summary.resources[:8]):
        print(f"  [{idx+1}] {res.portal_name} | {res.document_category.value} | Year: {res.exam_year or 'N/A'}")
        print(f"      Title:  {res.title}")
        print(f"      URL:    {res.source_url}")
        print(f"      Status: {res.download_status} | S3: {res.s3_key or 'None'}")
        if res.extracted_questions_count:
            print(f"      Downstream Extracted Questions: {res.extracted_questions_count}")

    if args.schedule_hours and args.schedule_hours > 0:
        interval_secs = args.schedule_hours * 3600
        print(f"\n[Scheduler Active] Next crawl in {args.schedule_hours} hours. Press Ctrl+C to terminate.")
        while True:
            await asyncio.sleep(interval_secs)
            print(f"\n[Scheduler Trigger] Running scheduled crawl at {time.strftime('%Y-%m-%d %H:%M:%S')}")
            await service.execute_crawl_job(req)

    return 0 if summary.status == "completed" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="SEPP Automated Web Crawler CLI")
    parser.add_argument(
        "--portals",
        nargs="+",
        default=["nta_jee"],
        choices=list(PORTAL_ADAPTERS.keys()),
        help="Target official examination portal IDs.",
    )
    parser.add_argument("--years", nargs="+", type=int, default=None, help="Filter for specific exam years.")
    parser.add_argument("--max-resources", type=int, default=5, help="Maximum resources to discover per portal.")
    parser.add_argument("--dry-run", action="store_true", help="Discover links without downloading files.")
    parser.add_argument("--no-ingest", dest="ingest", action="store_false", default=True, help="Skip downstream extractor.")
    parser.add_argument("--schedule-hours", type=float, default=None, help="Run recurring crawler every N hours.")
    args = parser.parse_args()

    return asyncio.run(run_crawler_cli(args))


if __name__ == "__main__":
    sys.exit(main())
