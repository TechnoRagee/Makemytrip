
"""
CLI Tool: Extract & Export Intracity Bus Routes with Bus Counts for Metropolitan Cities.
Usage:
    python extract_intracity_buses.py
    python extract_intracity_buses.py --output-dir data
"""

import argparse
import asyncio
import os
import sys

# Ensure src/ is on python path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from flight_aggregator.core.database import AsyncSessionFactory, init_db
from flight_aggregator.sources.intracity_bus_extractor import IntracityBusExtractor


async def main():
    parser = argparse.ArgumentParser(description="Extract Intracity Bus Routes & Fleet Counts for Tier-1 Metros.")
    parser.add_argument("--output-dir", default="data", help="Directory to save JSON and CSV files (default: data)")
    parser.add_argument("--skip-db", action="store_true", help="Skip populating MySQL database")
    args = parser.parse_args()

    print("=" * 70)
    print("TRAVIO INTRACITY METROPOLITAN BUS TELEMETRY EXTRACTOR")
    print("=" * 70)

    # 1. Export JSON and CSV
    print(f"\n[1/2] Exporting structured datasets to folder '{args.output_dir}'...")
    json_path, csv_path = IntracityBusExtractor.export_to_files(base_dir=args.output_dir)
    print(f"  [OK] JSON Dataset exported: {json_path} ({os.path.getsize(json_path):,} bytes)")
    print(f"  [OK] CSV Dataset exported:  {csv_path} ({os.path.getsize(csv_path):,} bytes)")

    # 2. Database Population
    if not args.skip_db:
        print("\n[2/2] Initializing database schema & syncing records...")
        from flight_aggregator.core.database import engine
        from sqlalchemy import text
        async with engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS intracity_bus_routes"))
        await init_db()
        async with AsyncSessionFactory() as session:
            stats = await IntracityBusExtractor.populate_database(session)
            print(f"  [OK] Synced {stats['cities']} Metropolitan Cities to database.")
            print(f"  [OK] Synced {stats['routes_added'] + stats['routes_updated']} Intracity Routes ({stats['routes_added']} new, {stats['routes_updated']} updated).")
    else:
        print("\n[2/2] Skipped database sync (--skip-db passed).")

    # 3. Print Metropolitan Fleet Summary Table
    print("\n" + "=" * 70)
    print("METROPOLITAN BUS TRANSIT NETWORK SUMMARY")
    print("=" * 70)
    print(f"{'City':<12} {'Operator':<18} {'Active Fleet':<14} {'Electric %':<12} {'Daily Ridership'}")
    print("-" * 70)
    for c in IntracityBusExtractor.get_city_summaries():
        elec_pct = f"{(c['electric_buses_count'] / c['total_active_fleet'] * 100):.1f}%"
        print(f"{c['city_name']:<12} {c['primary_operator'].split('(')[-1].replace(')', ''):<18} {c['total_active_fleet']:<14,d} {elec_pct:<12} {c['daily_ridership_lakhs']} Lakhs/day")

    print("=" * 70)
    print("Extraction and export completed successfully!\n")


if __name__ == "__main__":
    asyncio.run(main())
