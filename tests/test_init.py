"""Test the flume init."""

from collections.abc import Generator
from datetime import timedelta
import json
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.flume.const import DOMAIN
from homeassistant import config_entries
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .conftest import (
    DEVICE_LIST_URL,
    NOTIFICATIONS_URL,
    TOKEN_URL,
    USER_ID,
    token_path,
    token_response,
)


@pytest.fixture(autouse=True)
def platforms_fixture() -> Generator[None]:
    """Return the platforms to be loaded for this test."""
    # Arbitrary platform to ensure notifications are loaded
    with patch("custom_components.flume.PLATFORMS", [Platform.BINARY_SENSOR]):
        yield


def _calls(aioclient_mock: AiohttpClientMocker, url: str) -> list[tuple[Any, ...]]:
    """Return the requests made to a URL, ignoring the query string."""
    return [
        call
        for call in aioclient_mock.mock_calls
        if str(call[1].with_query(None)) == url
    ]


@pytest.mark.usefixtures("access_token", "device_list", "notifications_list")
async def test_setup_config_entry(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Test load and unload of a ConfigEntry."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is config_entries.ConfigEntryState.LOADED

    # One password login, written to the token file used by the core integration.
    token_calls = _calls(aioclient_mock, TOKEN_URL)
    assert len(token_calls) == 1
    assert token_calls[0][2]["grant_type"] == "password"
    assert "access_token" in json.loads(token_path(hass).read_text())

    # Read and unread notifications, newest first, in a single request.
    notification_calls = _calls(aioclient_mock, NOTIFICATIONS_URL)
    assert len(notification_calls) == 1
    query = notification_calls[0][1].query
    assert "read" not in query
    assert query["sort_direction"] == "DESC"
    assert query["limit"] == "50"

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is config_entries.ConfigEntryState.NOT_LOADED


@pytest.mark.usefixtures("device_list", "notifications_list")
async def test_setup_reuses_stored_token(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Test a valid token left by the core integration avoids a new login."""
    stored = token_response()["data"][0]
    token_path(hass).write_text(json.dumps(stored))

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is config_entries.ConfigEntryState.LOADED
    assert not _calls(aioclient_mock, TOKEN_URL)
    device_calls = _calls(aioclient_mock, DEVICE_LIST_URL)
    assert device_calls[0][3]["Authorization"] == f"Bearer {stored['access_token']}"


@pytest.mark.usefixtures("device_list", "notifications_list")
async def test_token_is_refreshed_before_it_expires(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test polling keeps working after the four hour access token runs out."""
    aioclient_mock.post(TOKEN_URL, json=token_response(serial=0))

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is config_entries.ConfigEntryState.LOADED

    # Flume answers the refresh grant with a new four hour token.
    aioclient_mock.clear_requests()
    aioclient_mock.post(TOKEN_URL, json=token_response(8 * 3600, serial=1))
    aioclient_mock.get(DEVICE_LIST_URL, json={"data": []})
    aioclient_mock.get(NOTIFICATIONS_URL, json={"data": []})

    # Poll just inside the refresh window of the first token.
    freezer.tick(timedelta(hours=3, minutes=59))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    token_calls = _calls(aioclient_mock, TOKEN_URL)
    assert len(token_calls) == 1
    assert token_calls[0][2]["grant_type"] == "refresh_token"
    assert token_calls[0][2]["refresh_token"] == "refresh-token-0"

    new_token = token_response(8 * 3600, serial=1)["data"][0]["refresh_token"]
    assert json.loads(token_path(hass).read_text())["refresh_token"] == new_token

    notification_calls = _calls(aioclient_mock, NOTIFICATIONS_URL)
    assert notification_calls
    stored = json.loads(token_path(hass).read_text())
    assert (
        notification_calls[-1][3]["Authorization"] == f"Bearer {stored['access_token']}"
    )
    coordinator = config_entry.runtime_data.notifications_coordinator
    assert coordinator.last_update_success
    assert not hass.config_entries.flow.async_progress()


@pytest.mark.usefixtures("device_list", "notifications_list")
async def test_login_again_when_refresh_token_is_rejected(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Test a rejected refresh token falls back to the stored password."""
    expired = token_response(expires_in=-60, serial=0)["data"][0]
    token_path(hass).write_text(json.dumps(expired))

    async def token_endpoint(
        method: str, url: Any, data: dict[str, Any]
    ) -> AiohttpClientMockResponse:
        if data["grant_type"] == "refresh_token":
            return AiohttpClientMockResponse(
                method, url, status=400, json={"error": "invalid_grant"}
            )
        return AiohttpClientMockResponse(method, url, json=token_response(serial=1))

    aioclient_mock.post(TOKEN_URL, side_effect=token_endpoint)

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is config_entries.ConfigEntryState.LOADED
    assert [call[2]["grant_type"] for call in _calls(aioclient_mock, TOKEN_URL)] == [
        "refresh_token",
        "password",
    ]
    assert not hass.config_entries.flow.async_progress()


@pytest.mark.usefixtures("access_token")
async def test_device_list_timeout(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Test error handling for a timeout when listing devices."""
    aioclient_mock.get(DEVICE_LIST_URL, exc=TimeoutError)

    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is config_entries.ConfigEntryState.SETUP_RETRY


@pytest.mark.usefixtures("access_token")
async def test_device_list_server_error(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Test a Flume outage is retried instead of asking for a new password."""
    aioclient_mock.get(DEVICE_LIST_URL, status=503, json={})

    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is config_entries.ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()


async def test_reauth_when_password_is_rejected(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Test a rejected login starts a reauthentication flow."""
    aioclient_mock.post(TOKEN_URL, status=401, json={})

    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is config_entries.ConfigEntryState.SETUP_ERROR

    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["step_id"] == "reauth_confirm"


@pytest.mark.usefixtures("access_token")
async def test_reauth_when_unauthorized(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Test error handling for an authentication error when listing devices."""
    aioclient_mock.get(DEVICE_LIST_URL, status=401, json={})

    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is config_entries.ConfigEntryState.SETUP_ERROR

    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["step_id"] == "reauth_confirm"


@pytest.mark.usefixtures("access_token", "device_list", "notifications_list")
async def test_list_notifications_service(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
) -> None:
    """Test the list notifications service."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is config_entries.ConfigEntryState.LOADED

    response = await hass.services.async_call(
        DOMAIN,
        "list_notifications",
        {},
        target={
            "config_entry": config_entry.entry_id,
        },
        blocking=True,
        return_response=True,
    )
    notifications = response.get("notifications")
    assert notifications
    assert len(notifications) == 1
    assert notifications[0].get("user_id") == USER_ID


@pytest.mark.usefixtures("access_token", "device_list", "notifications_list")
async def test_list_notifications_service_config_entry_errors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
) -> None:
    """Test error handling for notification service with invalid config entries."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is config_entries.ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is config_entries.ConfigEntryState.NOT_LOADED

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "list_notifications",
            {},
            target={
                "config_entry": config_entry.entry_id,
            },
            blocking=True,
            return_response=True,
        )

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "list_notifications",
            {},
            target={
                "config_entry": "does-not-exist",
            },
            blocking=True,
            return_response=True,
        )
