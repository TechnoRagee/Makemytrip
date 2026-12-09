"""
Integration test for raw archiving and data normalization storage pipeline.
"""

from datetime import date
import pytest
from sqlalchemy import select
from flight_aggregator.core.database import AsyncSessionFactory
from flight_aggregator.models.flight import Flight
from flight_aggregator.models.fare import FlightFare
from flight_aggregator.models.search import RawDataArchive, CollectionRun, DataSource
from flight_aggregator.pipeline.storage import PipelineStorage
from flight_aggregator.sources.mock_source import MockFlightSource
from flight_aggregator.schemas.search import FlightSearchRequest


@pytest.mark.asyncio
async def test_pipeline_storage_flow():
    req = FlightSearchRequest(
        origin="BLR",
        destination="HYD",
        departure_date=date(2026, 11, 5),
    )
    source = MockFlightSource()
    batch = await source.collect(req)

    async with AsyncSessionFactory() as session:
        # Create or fetch test DataSource and CollectionRun
        ds_stmt = select(DataSource).where(DataSource.name == "TEST_PIPELINE_SOURCE")
        ds = (await session.execute(ds_stmt)).scalar_one_or_none()
        if not ds:
            ds = DataSource(name="TEST_PIPELINE_SOURCE", source_type="MOCK")
            session.add(ds)
            await session.flush()

        run = CollectionRun(data_source_id=ds.id, search_hash=req.search_hash, status="RUNNING")
        session.add(run)
        await session.flush()
        run_id = run.id

        persisted, rejected = await PipelineStorage.process_and_store_batch(
            session=session,
            batch=batch,
            collection_run_id=run_id,
        )
        await session.commit()

        assert persisted > 0
        assert rejected == 0

        # Verify raw data archive
        archives = (await session.execute(select(RawDataArchive).where(RawDataArchive.collection_run_id == run_id))).scalars().all()
        assert len(archives) == 1
        assert archives[0].search_hash == req.search_hash

        # Verify flights and fares
        flights = (await session.execute(select(Flight))).scalars().all()
        assert len(flights) >= persisted

        fares = (await session.execute(select(FlightFare))).scalars().all()
        assert len(fares) >= persisted
