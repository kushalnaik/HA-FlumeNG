"""The Flume integration, backed by PyFlumeNG.

This custom integration overrides the Flume integration bundled with
Home Assistant. It keeps the same domain, entities and unique IDs, but talks
to Flume through PyFlumeNG, which renews the short-lived access token before it
expires and signs in again when Flume rejects the stored refresh token.
"""

from aiohttp import ClientError
from pyflumeng import (
    AsyncFlumeClient,
    AsyncPersonalAuth,
    FlumeAuthError,
    FlumeError,
)

from homeassistant.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_PASSWORD,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS
from .coordinator import (
    FlumeConfigEntry,
    FlumeNotificationDataUpdateCoordinator,
    FlumeRuntimeData,
)
from .services import async_setup_services
from .util import token_file_path

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up Flume."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FlumeConfigEntry) -> None:
    """Set up flume from a config entry."""
    config = entry.data
    username = config[CONF_USERNAME]

    # The token file has the same name and format as the one written by the
    # bundled integration, so an existing login is picked up as is.
    auth = AsyncPersonalAuth(
        username,
        config[CONF_PASSWORD],
        config[CONF_CLIENT_ID],
        config[CONF_CLIENT_SECRET],
        http_session=async_get_clientsession(hass),
        flume_token_file=token_file_path(hass, username),
        recover_invalid_grant=True,
    )
    client = AsyncFlumeClient(auth)

    try:
        devices = [device.to_dict() for device in await client.list_devices()]
    except FlumeAuthError as ex:
        raise ConfigEntryAuthFailed from ex
    except (FlumeError, ClientError, OSError) as ex:
        raise ConfigEntryNotReady from ex

    entry.runtime_data = FlumeRuntimeData(
        client=client,
        devices=devices,
        notifications_coordinator=FlumeNotificationDataUpdateCoordinator(
            hass=hass, config_entry=entry, client=client
        ),
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: FlumeConfigEntry) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
    await entry.runtime_data.client.close()
