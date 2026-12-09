"""
Service layer for Intracity Metropolitan Bus transit networks & telemetry.
"""

from typing import List, Optional, Tuple
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.models.intracity_bus import IntracityCitySummary, IntracityBusRoute
from flight_aggregator.sources.intracity_bus_extractor import IntracityBusExtractor
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import escape_like_wildcards


class IntracityBusService:
    @staticmethod
    async def get_cities(session: AsyncSession) -> List[IntracityCitySummary]:
        """Fetch all metropolitan city transit summaries."""
        stmt = select(IntracityCitySummary).order_by(IntracityCitySummary.total_active_fleet.desc())
        result = await session.execute(stmt)
        cities = list(result.scalars().all())

        if not cities:
            # Lazy initialize if DB was empty
            logger.info("Intracity cities table empty in DB, seeding from extractor...")
            await IntracityBusExtractor.populate_database(session)
            result = await session.execute(stmt)
            cities = list(result.scalars().all())

        return cities

    @staticmethod
    async def get_routes(
        session: AsyncSession,
        city: Optional[str] = None,
        operator: Optional[str] = None,
        bus_type: Optional[str] = None,
        search: Optional[str] = None,
        is_electric: Optional[bool] = None,
        is_airport: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Tuple[List[IntracityBusRoute], int]:
        """
        Query routes with optional city, operator, propulsion filters and text search.
        Returns (list_of_routes, total_count).
        """
        stmt = select(IntracityBusRoute)
        count_stmt = select(func.count(IntracityBusRoute.id))

        filters = []
        if city:
            c_clean = city.strip().title()
            filters.append(IntracityBusRoute.city == c_clean)

        if operator:
            op_pattern = f"%{escape_like_wildcards(operator)}%"
            filters.append(IntracityBusRoute.operator.ilike(op_pattern, escape="!"))

        if bus_type:
            bt_pattern = f"%{escape_like_wildcards(bus_type)}%"
            filters.append(IntracityBusRoute.bus_type.ilike(bt_pattern, escape="!"))

        if is_electric is not None:
            if is_electric:
                filters.append(IntracityBusRoute.bus_type.ilike("%ELECTRIC%"))
            else:
                filters.append(~IntracityBusRoute.bus_type.ilike("%ELECTRIC%"))

        if is_airport is not None:
            airport_cond = or_(
                IntracityBusRoute.origin_terminal.ilike("%Airport%"),
                IntracityBusRoute.destination_terminal.ilike("%Airport%"),
                IntracityBusRoute.major_stops.ilike("%Airport%"),
                IntracityBusRoute.route_number.ilike("KIA%"),
            )
            if is_airport:
                filters.append(airport_cond)
            else:
                filters.append(~airport_cond)

        if search:
            s_clean = f"%{escape_like_wildcards(search)}%"
            filters.append(
                or_(
                    IntracityBusRoute.route_number.ilike(s_clean, escape="!"),
                    IntracityBusRoute.origin_terminal.ilike(s_clean, escape="!"),
                    IntracityBusRoute.destination_terminal.ilike(s_clean, escape="!"),
                    IntracityBusRoute.reverse_direction.ilike(s_clean, escape="!"),
                    IntracityBusRoute.depot_name.ilike(s_clean, escape="!"),
                    IntracityBusRoute.major_stops.ilike(s_clean, escape="!"),
                )
            )

        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        # Order by active buses count descending (high-frequency corridors first)
        stmt = stmt.order_by(IntracityBusRoute.bus_count.desc(), IntracityBusRoute.route_number.asc())

        # Pagination
        offset = (page - 1) * page_size
        stmt = stmt.offset(offset).limit(page_size)

        total_res = await session.execute(count_stmt)
        total = total_res.scalar_one()

        if total == 0 and not city and not search:
            # Seed DB if completely empty
            logger.info("Intracity routes table empty, seeding...")
            await IntracityBusExtractor.populate_database(session)
            total_res = await session.execute(count_stmt)
            total = total_res.scalar_one()

        routes_res = await session.execute(stmt)
        routes = list(routes_res.scalars().all())

        return routes, total

    @staticmethod
    async def get_route_by_id(session: AsyncSession, route_id: int) -> Optional[IntracityBusRoute]:
        """Fetch single route details."""
        stmt = select(IntracityBusRoute).where(IntracityBusRoute.id == route_id)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()
