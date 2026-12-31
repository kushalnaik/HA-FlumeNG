"""Test the flume sensor."""

from collections.abc import Generator
from datetime import timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from homeassistant.const import STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from .conftest import QUERY_URL

# Entity names and unique IDs match the integration bundled with Home Assistant.
SENSORS = {
    "current_interval": "sensor.flume_sensor_sensor_location_current",
    "month_to_date": "sensor.flume_sensor_sensor_location_current_month",
    "week_to_date": "sensor.flume_sensor_sensor_location_current_week",
    "today": "sensor.flume_sensor_sensor_location_current_day",
    "last_60_min": "sensor.flume_sensor_sensor_location_60_minutes",
    "last_24_hrs": "sensor.flume_sensor_sensor_location_24_hours",
    "last_30_days": "sensor.flume_sensor_sensor_location_30_days",
}


@pytest.fixture(autouse=True)
def platforms_fixture() -> Generator[None]:
    """Return the platforms to be loaded for this test."""
    with patch("custom_components.flume.PLATFORMS", [Platform.SENSOR]):
        yield


@pytest.mark.usefixtures("access_token", "device_list", "usage_query")
async def test_sensors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test sensors are created for the sensor device and report usage."""
    hass.config.units = US_CUSTOMARY_SYSTEM
    # 02:30 UTC is still the evening of the 14th in New York.
    freezer.move_to("2026-06-15 02:30:00+00:00")

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    entries = er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)
    assert {entry.unique_id: entry.entity_id for entry in entries} == {
        f"{key}_1234": entity_id for key, entity_id in SENSORS.items()
    }

    for entity_id in SENSORS.values():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert float(state.state) == 1.0, entity_id

    # All seven totals come from a single request in the sensor's time zone.
    query_calls = [
        call for call in aioclient_mock.mock_calls if str(call[1]) == QUERY_URL
    ]
    assert len(query_calls) == 1
    queries = query_calls[0][2]["queries"]
    assert {query["request_id"] for query in queries} == set(SENSORS)
    today = next(query for query in queries if query["request_id"] == "today")
    assert today["since_datetime"] == "2026-06-14 00:00:00"
    assert today["until_datetime"] == "2026-06-14 22:30:00"


@pytest.mark.usefixtures("access_token", "device_list", "usage_query")
async def test_sensors_unavailable_when_query_fails(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test a failing usage query marks the sensors unavailable without reauth."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    aioclient_mock.clear_requests()
    aioclient_mock.post(QUERY_URL, status=503, json={})

    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(SENSORS["today"]).state == STATE_UNAVAILABLE
    assert not hass.config_entries.flow.async_progress()


@pytest.mark.usefixtures("access_token", "device_list", "usage_query")
async def test_reauth_when_query_is_unauthorized(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test credentials rejected while polling start a reauthentication flow."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    aioclient_mock.clear_requests()
    aioclient_mock.post(QUERY_URL, status=401, json={})
    aioclient_mock.post("https://api.flumewater.com/oauth/token", status=401, json={})

    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["step_id"] == "reauth_confirm"
