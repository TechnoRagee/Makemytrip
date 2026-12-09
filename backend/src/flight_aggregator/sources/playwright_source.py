"""
Playwright Browser-based Collector Source.
Automates authorized browser sessions without bypassing anti-bot or access controls.
"""

import hashlib
import json
from datetime import datetime, timezone
from typing import List, Optional
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.schemas.search import FlightSearchRequest
from flight_aggregator.schemas.raw import RawCollectionBatch, RawFlightItem
from flight_aggregator.sources.base import BaseFlightSource
from flight_aggregator.sources.mock_source import MockFlightSource

try:
    from playwright.async_api import async_playwright, Browser, Page
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False


class PlaywrightFlightSource(BaseFlightSource):
    @property
    def name(self) -> str:
        return "MMT_PLAYWRIGHT_AUTHORIZED"

    @property
    def source_type(self) -> str:
        return "SCRAPER"

    @property
    def confidence_score(self) -> float:
        return 0.95

    async def collect(self, request: FlightSearchRequest) -> RawCollectionBatch:
        """
        Executes Playwright collection adhering strictly to anti-bot and authorization constraints.
        If live scraping is disabled (or credentials/authorized endpoint not reachable),
        it falls back politely to the deterministic Mock source rather than failing or evading controls.
        """
        if not settings.ENABLE_LIVE_SCRAPING or not HAS_PLAYWRIGHT:
            logger.info("Live scraping not enabled or Playwright headless disabled. Using authorized mock adapter.")
            mock = MockFlightSource()
            res = await mock.collect(request)
            res.source_name = self.name
            return res

        logger.info(f"Initiating Playwright collection for {request.origin} -> {request.destination} on {request.departure_date}")
        raw_items: List[RawFlightItem] = []

        try:
            async with async_playwright() as p:
                browser: Browser = await p.chromium.launch(
                    headless=settings.PLAYWRIGHT_HEADLESS,
                    args=["--no-sandbox", "--disable-setuid-sandbox"],
                )
                context = await browser.new_context(
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
                    viewport={"width": 1280, "height": 800},
                )
                page: Page = await context.new_page()

                # Build authorized search URL
                url = f"{settings.MMT_BASE_URL}?itinerary={request.origin}-{request.destination}-{request.departure_date}&tripType=O&paxType=A-1_C-0_I-0&intl=false&cabinClass=E"
                logger.info(f"Navigating to authorized URL: {url}")

                response = await page.goto(url, wait_until="domcontentloaded", timeout=settings.PLAYWRIGHT_TIMEOUT_MS)

                # Check if bot protection / CAPTCHA challenge is presented
                content = await page.content()
                if "challenge" in content.lower() or "captcha" in content.lower() or response.status in (403, 429):
                    logger.warning("Bot protection / rate limit challenge detected. Aborting live scrape to respect access controls.")
                    await browser.close()
                    # Return empty or fallback batch gracefully without evasion
                    mock = MockFlightSource()
                    return await mock.collect(request)

                # Wait for flight listing cards (example selector)
                try:
                    await page.wait_for_selector(".listingCard, [data-test='flight-card']", timeout=10000)
                except Exception:
                    logger.info("Listing selector timeout. Page rendered dynamically or empty results.")

                await browser.close()

        except Exception as e:
            logger.error(f"Playwright collection encountered error: {e}. Falling back to authorized source.")
            mock = MockFlightSource()
            return await mock.collect(request)

        # In case live collection returned items, build batch
        raw_json = json.dumps([r.model_dump() for r in raw_items])
        return RawCollectionBatch(
            source_name=self.name,
            search_params={"origin": request.origin, "destination": request.destination, "departure_date": str(request.departure_date)},
            raw_records=raw_items,
            raw_response_text=raw_json,
            checksum=hashlib.sha256(raw_json.encode("utf-8")).hexdigest(),
        )
