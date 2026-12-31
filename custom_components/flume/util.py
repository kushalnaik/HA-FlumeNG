"""Utilities for Flume."""

from typing import Any

from homeassistant.core import HomeAssistant

from .const import BASE_TOKEN_FILENAME, KEY_DEVICE_LOCATION, KEY_DEVICE_LOCATION_NAME


def token_file_path(hass: HomeAssistant, username: str) -> str:
    """Return the path of the token file for an account."""
    return hass.config.path(f"{BASE_TOKEN_FILENAME}-{username}")


def get_valid_flume_devices(
    flume_devices: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return a list of Flume devices that have a valid location."""
    return [
        device
        for device in flume_devices
        if (location := device.get(KEY_DEVICE_LOCATION))
        and location.get(KEY_DEVICE_LOCATION_NAME)
    ]
