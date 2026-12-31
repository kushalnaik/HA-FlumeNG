"""Flume test fixtures."""

from pathlib import Path
import time
from typing import Any

import jwt
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.flume.const import DOMAIN
from homeassistant.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_PASSWORD,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant

USER_ID = "test-user-id"
USERNAME = "test-username"
REFRESH_TOKEN = "refresh-token"
API_URL = "https://api.flumewater.com"
TOKEN_URL = f"{API_URL}/oauth/token"
DEVICE_LIST_URL = f"{API_URL}/users/{USER_ID}/devices"
NOTIFICATIONS_URL = f"{API_URL}/users/{USER_ID}/notifications"
QUERY_URL = f"{API_URL}/users/{USER_ID}/devices/1234/query"
BRIDGE_DEVICE = {
    "id": "5678",
    "type": 1,  # Bridge
    "location": {
        "name": "Bridge Location",
    },
    "name": "Flume Bridge",
    "connected": True,
}
SENSOR_DEVICE = {
    "id": "1234",
    "type": 2,  # Sensor
    "location": {
        "name": "Sensor Location",
        "tz": "America/New_York",
    },
    "name": "Flume Sensor",
    "connected": True,
}
NOTIFICATION = {
    "id": 111111,
    "device_id": "6248148189204194987",
    "user_id": USER_ID,
    "type": 1,
    "message": (
        "Low Flow Leak triggered at Home."
        " Water has been running for 2 hours"
        " averaging 0.43 gallons every minute."
    ),
    "created_datetime": "2020-01-15T16:33:39.000Z",
    "title": "Potential Leak Detected!",
    "read": True,
    "extra": {
        "query": {
            "request_id": "SYSTEM_TRIGGERED_USAGE_ALERT",
            "since_datetime": "2020-01-15 06:33:59",
            "until_datetime": "2020-01-15 08:33:59",
            "tz": "America/Los_Angeles",
            "bucket": "MIN",
            "raw": False,
            "group_multiplier": 2,
            "device_id": ["6248148189204194987"],
        }
    },
    "event_rule": "Low Flow Leak",
}

TOKEN_SIGNING_KEY = "flume-test-token-signing-key-0123"


def encode_access_token(expires_in: float = 4 * 3600, serial: int = 0) -> str:
    """Encode an access token like the ones Flume issues."""
    payload = {
        "user_id": USER_ID,
        "exp": int(time.time() + expires_in),
        "serial": serial,
    }
    return jwt.encode(payload, key=TOKEN_SIGNING_KEY)


def token_response(expires_in: float = 4 * 3600, serial: int = 0) -> dict[str, Any]:
    """Build the body of a token endpoint response."""
    return {
        "data": [
            {
                "token_type": "bearer",
                "access_token": encode_access_token(expires_in, serial),
                "expires_in": int(expires_in),
                "refresh_token": f"{REFRESH_TOKEN}-{serial}",
            }
        ]
    }


def token_path(hass: HomeAssistant) -> Path:
    """Return the token file of the test account."""
    return Path(hass.config.path(f"FLUME_TOKEN_FILE-{USERNAME}"))


@pytest.fixture(autouse=True)
def config_dir_fixture(hass: HomeAssistant, tmp_path: Path) -> None:
    """Keep token files out of the shared test configuration directory."""
    hass.config.config_dir = str(tmp_path)


@pytest.fixture(name="config_entry")
def config_entry_fixture(hass: HomeAssistant) -> MockConfigEntry:
    """Fixture to create a config entry."""
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title=USERNAME,
        unique_id=USERNAME,
        data={
            CONF_USERNAME: USERNAME,
            CONF_PASSWORD: "test-password",
            CONF_CLIENT_ID: "client_id",
            CONF_CLIENT_SECRET: "client_secret",
        },
    )
    config_entry.add_to_hass(hass)
    return config_entry


@pytest.fixture(name="access_token")
def access_token_fixture(aioclient_mock: AiohttpClientMocker) -> None:
    """Fixture to setup the access token."""
    aioclient_mock.post(TOKEN_URL, json=token_response())


@pytest.fixture(name="battery_level")
def battery_level_fixture() -> str | None:
    """Fixture for the battery level reported by the sensor device.

    `None` omits the key entirely, as bridge devices do.
    """
    return "high"


@pytest.fixture(name="device_list")
def device_list_fixture(
    aioclient_mock: AiohttpClientMocker, battery_level: str | None
) -> None:
    """Fixture to setup the device list API response."""
    sensor_device = SENSOR_DEVICE.copy()
    if battery_level is not None:
        sensor_device["battery_level"] = battery_level
    aioclient_mock.get(DEVICE_LIST_URL, json={"data": [BRIDGE_DEVICE, sensor_device]})


@pytest.fixture(name="notifications")
def notifications_fixture() -> list[dict[str, Any]]:
    """Fixture for the notifications returned by the API."""
    return [NOTIFICATION]


@pytest.fixture(name="notifications_list")
def notifications_list_fixture(
    aioclient_mock: AiohttpClientMocker, notifications: list[dict[str, Any]]
) -> None:
    """Fixture to setup the notification list API response."""
    aioclient_mock.get(NOTIFICATIONS_URL, json={"data": notifications})


@pytest.fixture(name="usage_query")
def usage_query_fixture(aioclient_mock: AiohttpClientMocker) -> None:
    """Fixture answering every usage query with one gallon per bucket."""

    async def respond(method: str, url: Any, data: Any) -> Any:
        return AiohttpClientMockResponse(
            method,
            url,
            json={
                "data": [
                    {
                        query["request_id"]: [
                            {"datetime": query["since_datetime"], "value": 1.0}
                        ]
                        for query in data["queries"]
                    }
                ]
            },
        )

    aioclient_mock.post(QUERY_URL, side_effect=respond)
