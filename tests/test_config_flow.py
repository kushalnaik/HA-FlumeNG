"""Test the flume config flow."""

from collections.abc import Generator
import json
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.flume.const import DOMAIN
from homeassistant import config_entries
from homeassistant.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_PASSWORD,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import DEVICE_LIST_URL, TOKEN_URL, USERNAME, token_path, token_response

USER_INPUT = {
    CONF_USERNAME: USERNAME,
    CONF_PASSWORD: "test-password",
    CONF_CLIENT_ID: "client_id",
    CONF_CLIENT_SECRET: "client_secret",
}


@pytest.fixture(autouse=True)
def setup_entry_fixture() -> Generator[Any]:
    """Skip setting up the entry created or reloaded by the flow."""
    with patch(
        "custom_components.flume.async_setup_entry", return_value=None
    ) as mock_setup_entry:
        yield mock_setup_entry


@pytest.mark.usefixtures("access_token", "device_list")
async def test_form(hass: HomeAssistant, setup_entry_fixture: Any) -> None:
    """Test we get the form and can setup from user input."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == USERNAME
    assert result["data"] == USER_INPUT
    assert result["result"].unique_id == USERNAME
    assert len(setup_entry_fixture.mock_calls) == 1
    # The validated login is kept for the config entry.
    assert "access_token" in json.loads(token_path(hass).read_text())


@pytest.mark.usefixtures("device_list")
async def test_form_invalid_auth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test we handle rejected credentials and can recover."""
    # A token from an earlier login must not vouch for the entered password.
    token_path(hass).write_text(json.dumps(token_response()["data"][0]))
    aioclient_mock.post(TOKEN_URL, status=401, json={})

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"password": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.post(TOKEN_URL, json=token_response())
    aioclient_mock.get(DEVICE_LIST_URL, json={"data": [{"id": "1234", "type": 2}]})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    "token_kwargs", [{"exc": TimeoutError}, {"status": 503, "json": {}}]
)
async def test_form_cannot_connect(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    token_kwargs: dict[str, Any],
) -> None:
    """Test we handle Flume being unreachable or failing."""
    aioclient_mock.post(TOKEN_URL, **token_kwargs)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.usefixtures("access_token")
async def test_form_no_devices(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test an account without devices is not set up."""
    aioclient_mock.get(DEVICE_LIST_URL, json={"data": []})

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.usefixtures("access_token", "device_list")
async def test_form_already_configured(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Test an account can only be set up once."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.usefixtures("device_list")
async def test_reauth(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Test we can reauth with a new password."""
    old_token = token_response(serial=0)["data"][0]
    token_path(hass).write_text(json.dumps(old_token))

    result = await config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    aioclient_mock.post(TOKEN_URL, status=401, json={})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "wrong-password"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"password": "invalid_auth"}
    assert json.loads(token_path(hass).read_text()) == old_token

    aioclient_mock.clear_requests()
    aioclient_mock.post(TOKEN_URL, exc=TimeoutError)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    aioclient_mock.clear_requests()
    aioclient_mock.post(TOKEN_URL, json=token_response(serial=1))
    aioclient_mock.get(DEVICE_LIST_URL, json={"data": [{"id": "1234", "type": 2}]})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_PASSWORD] == "new-password"
    assert aioclient_mock.mock_calls[0][2]["password"] == "new-password"
    # The token of the new login replaces the stored one.
    assert json.loads(token_path(hass).read_text())["refresh_token"] == (
        "refresh-token-1"
    )
