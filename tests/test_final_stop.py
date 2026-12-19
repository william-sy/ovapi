"""Test the final stop lookup."""
from unittest.mock import AsyncMock, MagicMock

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ovapi import OVAPIDataUpdateCoordinator
from custom_components.ovapi.api import OVAPIClient


def _pass(stop_type: str, time: str) -> dict:
    return {
        "LinePublicNumber": "3",
        "LinePlanningNumber": "22703",
        "LineDirection": 2,
        "JourneyPatternCode": 1,
        "DataOwnerCode": "ARR",
        "DestinationName50": "Vught de Baarzen",
        "JourneyStopType": stop_type,
        "ExpectedArrivalTime": time,
    }


async def test_final_stop(hass: HomeAssistant) -> None:
    """Terminating trips are skipped and each route is looked up once."""
    client = OVAPIClient(MagicMock())
    client.get_stop_info = AsyncMock(
        return_value={
            "63000243": {
                "Passes": {
                    "arriving": _pass("LAST", "2026-12-19T22:00:00"),
                    "first": _pass("FIRST", "2026-12-19T22:10:00"),
                    "second": _pass("FIRST", "2026-12-19T22:20:00"),
                }
            }
        }
    )
    client.get_final_stop = AsyncMock(return_value="Vught, Vijverbosweg")
    coordinator = OVAPIDataUpdateCoordinator(
        hass, MockConfigEntry(domain="ovapi"), client, ["63000243"], None, None, 60
    )

    buses = await coordinator._async_update_data()

    assert [bus["journey_key"] for bus in buses] == ["first", "second"]
    assert [bus["final_stop"] for bus in buses] == ["Vught, Vijverbosweg"] * 2
    client.get_final_stop.assert_awaited_once_with("first")


async def test_final_stop_failure(hass: HomeAssistant) -> None:
    """A failing lookup does not fail the update."""
    client = OVAPIClient(MagicMock())
    client.get_stop_info = AsyncMock(
        return_value={
            "63000243": {"Passes": {"first": _pass("FIRST", "2026-12-19T22:10:00")}}
        }
    )
    client.get_final_stop = AsyncMock(side_effect=TimeoutError)
    coordinator = OVAPIDataUpdateCoordinator(
        hass, MockConfigEntry(domain="ovapi"), client, ["63000243"], None, None, 60
    )

    buses = await coordinator._async_update_data()

    assert buses[0]["final_stop"] is None


def test_terminus_shows_arrivals() -> None:
    """A platform where every trip ends still lists them."""
    client = OVAPIClient(MagicMock())
    data = {
        "63145630": {"Passes": {"arriving": _pass("LAST", "2026-12-19T23:59:00")}}
    }

    assert [bus["journey_key"] for bus in client.filter_passes(data)] == ["arriving"]
