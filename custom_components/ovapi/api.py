"""API client for OVAPI.nl."""
import asyncio
import logging
from datetime import datetime
from typing import Any

import aiohttp

from .const import API_BASE_URL, API_TIMEOUT

_LOGGER = logging.getLogger(__name__)


class OVAPIClient:
    """OVAPI API client."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        """Initialize the API client."""
        self._session = session

    async def get_stop_info(self, stop_code: str) -> dict[str, Any]:
        """Get information for a specific stop."""
        url = f"{API_BASE_URL}/tpc/{stop_code}"
        
        try:
            async with asyncio.timeout(API_TIMEOUT):
                response = await self._session.get(url)
                response.raise_for_status()
                data = await response.json()
                return data
        except asyncio.TimeoutError as err:
            _LOGGER.error("Timeout fetching data from OVAPI: %s", err)
            raise
        except aiohttp.ClientError as err:
            _LOGGER.error("Error fetching data from OVAPI: %s", err)
            raise
        except Exception as err:
            _LOGGER.error("Unexpected error fetching data from OVAPI: %s", err)
            raise

    def filter_passes(
        self,
        stop_data: dict[str, Any],
        line_number: str | None = None,
        destination: str | None = None,
    ) -> list[dict[str, Any]]:
        """Filter passes by line number and destination."""
        passes = []
        
        # OVAPI /tpc/ endpoint returns: {stop_code: {"Stop": {...}, "Passes": {...}}}
        for stop_code, stop_info in stop_data.items():
            if not isinstance(stop_info, dict):
                continue
            
            # Check if we have the new format with "Passes" directly
            if "Passes" in stop_info:
                for pass_key, pass_data in stop_info["Passes"].items():
                    pass_line = pass_data.get("LinePublicNumber")
                    pass_dest = pass_data.get("DestinationName50")
                    
                    # Skip passed buses
                    if pass_data.get("TripStopStatus") == "PASSED":
                        continue

                    # Skip trips that terminate here: you cannot board them
                    if pass_data.get("JourneyStopType") == "LAST":
                        continue
                    
                    # Filter by line number
                    if line_number and pass_line != line_number:
                        continue
                    
                    # Filter by destination
                    if destination and destination.lower() not in pass_dest.lower():
                        _LOGGER.debug("Filtered out: line=%s to %s (looking for '%s')", 
                                     pass_line, pass_dest, destination)
                        continue
                    
                    _LOGGER.debug("Including: line=%s to %s at %s", 
                                 pass_line, pass_dest, pass_data.get("ExpectedArrivalTime"))
                    
                    journey_number = pass_data.get("JourneyNumber")
                    passes.append({
                        "line_number": pass_line,
                        "destination": pass_dest,
                        "expected_arrival": pass_data.get("ExpectedArrivalTime"),
                        "target_arrival": pass_data.get("TargetArrivalTime"),
                        "delay": self._calculate_delay(
                            pass_data.get("ExpectedArrivalTime"),
                            pass_data.get("TargetArrivalTime")
                        ),
                        "transport_type": pass_data.get("TransportType"),
                        "stop_code": stop_code,  # Track which stop this bus is at
                        # Raw OVAPI identifiers, passed through unreduced for the
                        # optional KV6 live-tracking feature (see kv6.py) to match
                        # this exact trip against a real-time vehicle GPS fix.
                        # journey_number is coerced to str: OVAPI's JSON may give
                        # an int, KV6's XML is always a string, and both sides of
                        # the match key must compare equal.
                        "data_owner_code": pass_data.get("DataOwnerCode"),
                        "line_planning_number": pass_data.get("LinePlanningNumber"),
                        "journey_number": str(journey_number) if journey_number is not None else None,
                        "operation_date": pass_data.get("OperationDate"),
                        "journey_key": pass_key,
                        # Trips sharing this run the same route
                        "route_key": (
                            pass_data.get("DataOwnerCode"),
                            pass_data.get("LinePlanningNumber"),
                            pass_data.get("LineDirection"),
                            pass_data.get("JourneyPatternCode"),
                        ),
                    })
        
        # Sort by expected arrival time
        passes.sort(key=lambda x: x.get("expected_arrival", ""))
        return passes

    async def get_final_stop(self, journey_key: str) -> str | None:
        """Get the name of the last stop of a journey."""
        url = f"{API_BASE_URL}/journey/{journey_key}"

        async with asyncio.timeout(API_TIMEOUT):
            response = await self._session.get(url)
            response.raise_for_status()
            data = await response.json()

        for stop in data.get(journey_key, {}).get("Stops", {}).values():
            if stop.get("JourneyStopType") == "LAST":
                return stop.get("TimingPointName")
        return None

    def _calculate_delay(self, expected: str | None, target: str | None) -> int | None:
        """Calculate delay in minutes."""
        if not expected or not target:
            return None
        
        try:
            # OVAPI times are in format: "2023-12-01T14:30:00"
            expected_dt = datetime.fromisoformat(expected.replace("Z", "+00:00"))
            target_dt = datetime.fromisoformat(target.replace("Z", "+00:00"))
            delay_seconds = (expected_dt - target_dt).total_seconds()
            return int(delay_seconds / 60)
        except (ValueError, AttributeError) as err:
            _LOGGER.debug("Error calculating delay: %s", err)
            return None

    def get_time_until_departure(self, departure_time: str | None) -> int | None:
        """Get minutes until departure."""
        if not departure_time:
            return None
        
        try:
            departure_dt = datetime.fromisoformat(departure_time.replace("Z", "+00:00"))
            now = datetime.now(departure_dt.tzinfo)
            minutes = int((departure_dt - now).total_seconds() / 60)
            return max(0, minutes)  # Don't return negative values
        except (ValueError, AttributeError) as err:
            _LOGGER.debug("Error calculating time until departure: %s", err)
            return None
