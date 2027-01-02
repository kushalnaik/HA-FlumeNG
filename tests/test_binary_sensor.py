"""Tests for Flume binary sensors."""

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import SENSOR_DEVICE, USER_ID

BRIDGE_CONNECTED = "binary_sensor.flume_bridge_bridge_location_connectivity"
SENSOR_CONNECTED = "binary_sensor.flume_sensor_sensor_location_connectivity"
SENSOR_BATTERY = "binary_sensor.flume_sensor_sensor_location_battery"
SENSOR_LEAK = "binary_sensor.flume_sensor_sensor_location_leak_detected"
SENSOR_HIGH_FLOW = "binary_sensor.flume_sensor_sensor_location_high_flow"


def notification(event_rule_name: str, *, read: bool = False) -> dict[str, Any]:
    """Build a notification for the sensor device, unread unless told otherwise."""
    return {
        "id": 222222,
        "device_id": SENSOR_DEVICE["id"],
        "user_id": USER_ID,
        "type": 16,
        "message": f"{event_rule_name} triggered at Home.",
        "read": read,
        "extra": {"event_rule_name": event_rule_name},
    }


@pytest.fixture(autouse=True)
def platforms_fixture() -> Generator[None]:
    """Set up only the binary sensor platform."""
    with patch("custom_components.flume.PLATFORMS", [Platform.BINARY_SENSOR]):
        yield


@pytest.mark.usefixtures("access_token", "device_list", "notifications_list")
@pytest.mark.parametrize("notifications", [[]])
async def test_binary_sensors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Test binary sensors with no notification outstanding."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    entries = er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)
    # Unique IDs match the integration bundled with Home Assistant.
    assert {entry.unique_id: entry.entity_id for entry in entries} == {
        "connected_5678": BRIDGE_CONNECTED,
        "connected_1234": SENSOR_CONNECTED,
        "low_battery_1234": SENSOR_BATTERY,
        "leak_1234": SENSOR_LEAK,
        "flow_1234": SENSOR_HIGH_FLOW,
    }

    assert hass.states.get(BRIDGE_CONNECTED).state == STATE_ON
    assert hass.states.get(SENSOR_CONNECTED).state == STATE_ON
    assert hass.states.get(SENSOR_BATTERY).state == STATE_OFF
    assert hass.states.get(SENSOR_LEAK).state == STATE_OFF
    assert hass.states.get(SENSOR_HIGH_FLOW).state == STATE_OFF


@pytest.mark.usefixtures("access_token", "device_list", "notifications_list")
@pytest.mark.parametrize(
    ("notifications", "leak_state", "high_flow_state"),
    [
        ([notification("Flume Smart Leak Alert")], STATE_ON, STATE_OFF),
        ([notification("High Flow Alert")], STATE_OFF, STATE_ON),
        ([notification("Bridge Disconnection")], STATE_OFF, STATE_OFF),
        # A notification that was read in the Flume app no longer counts.
        ([notification("Flume Smart Leak Alert", read=True)], STATE_OFF, STATE_OFF),
        ([notification("High Flow Alert", read=True)], STATE_OFF, STATE_OFF),
        # An unread notification still counts next to a read one of another rule.
        (
            [
                notification("High Flow Alert"),
                notification("Flume Smart Leak Alert", read=True),
            ],
            STATE_OFF,
            STATE_ON,
        ),
    ],
)
async def test_notification_binary_sensors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    leak_state: str,
    high_flow_state: str,
) -> None:
    """Test only an unread notification turns on the matching binary sensor."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(SENSOR_LEAK).state == leak_state
    assert hass.states.get(SENSOR_HIGH_FLOW).state == high_flow_state


@pytest.mark.usefixtures("access_token", "device_list", "notifications_list")
@pytest.mark.parametrize(
    ("battery_level", "expected_state"),
    [
        ("low", STATE_ON),
        ("medium", STATE_OFF),
        ("high", STATE_OFF),
        ("unexpected", STATE_UNKNOWN),
        (None, STATE_UNKNOWN),
    ],
)
async def test_low_battery_binary_sensor(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    expected_state: str,
) -> None:
    """Test the low battery binary sensor follows the reported level."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(SENSOR_BATTERY).state == expected_state
