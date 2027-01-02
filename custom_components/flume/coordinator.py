"""Data update coordinators for the Flume integration."""

from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any, override

from aiohttp import ClientError
from pyflumeng import AsyncFlumeClient, FlumeAuthError, FlumeError

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DEVICE_CONNECTION_SCAN_INTERVAL,
    DEVICE_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    NOTIFICATION_LIMIT,
    NOTIFICATION_SCAN_INTERVAL,
)


@dataclass
class FlumeRuntimeData:
    """Runtime data for the Flume config entry."""

    client: AsyncFlumeClient
    devices: list[dict[str, Any]]
    notifications_coordinator: FlumeNotificationDataUpdateCoordinator


type FlumeConfigEntry = ConfigEntry[FlumeRuntimeData]


async def _async_call_flume[_T](request: Awaitable[_T]) -> _T:
    """Await a Flume API request and translate its errors for a coordinator.

    Rejected credentials start a reauthentication flow. PyFlumeNG has already
    refreshed the token, or signed in again, before it reports them.
    """
    try:
        return await request
    except FlumeAuthError as ex:
        raise ConfigEntryAuthFailed(
            f"Flume rejected the stored credentials: {ex}"
        ) from ex
    except (FlumeError, ClientError, OSError) as ex:
        raise UpdateFailed(f"Error communicating with flume API: {ex}") from ex


class FlumeDeviceDataUpdateCoordinator(DataUpdateCoordinator[dict[str, float | None]]):
    """Data update coordinator for an individual flume device."""

    config_entry: FlumeConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: FlumeConfigEntry,
        client: AsyncFlumeClient,
        device_id: str,
        device_timezone: str | None,
    ) -> None:
        """Initialize the Coordinator."""
        super().__init__(
            hass,
            config_entry=config_entry,
            name=DOMAIN,
            logger=LOGGER,
            update_interval=DEVICE_SCAN_INTERVAL,
        )

        self.client = client
        self.device_id = device_id
        self.device_timezone = device_timezone

    @override
    async def _async_update_data(self) -> dict[str, float | None]:
        """Get the latest data from the Flume."""
        summary = await _async_call_flume(
            self.client.get_usage_summary(
                self.device_id,
                device_tz=self.device_timezone,
                scan_interval=DEVICE_SCAN_INTERVAL,
            )
        )
        values = summary.to_dict()
        LOGGER.debug("Flume Device Data Update values=%s", values)
        return values


class FlumeDeviceConnectionUpdateCoordinator(DataUpdateCoordinator[None]):
    """Date update coordinator to read connected status from Devices endpoint."""

    config_entry: FlumeConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: FlumeConfigEntry,
        client: AsyncFlumeClient,
    ) -> None:
        """Initialize the Coordinator."""
        super().__init__(
            hass,
            config_entry=config_entry,
            name=DOMAIN,
            logger=LOGGER,
            update_interval=DEVICE_CONNECTION_SCAN_INTERVAL,
        )

        self.client = client
        self.connected: dict[str, bool] = {}
        self.battery_level: dict[str, str] = {}

    @override
    async def _async_update_data(self) -> None:
        """Update device connectivity and battery level."""
        devices = await _async_call_flume(self.client.list_devices())
        self.connected = {str(device.id): device.connected for device in devices}
        # Only sensors report a battery level.
        self.battery_level = {
            str(device.id): device.battery_level
            for device in devices
            if device.battery_level is not None
        }
        LOGGER.debug(
            "Connectivity %s battery level %s", self.connected, self.battery_level
        )


class FlumeNotificationDataUpdateCoordinator(DataUpdateCoordinator[None]):
    """Data update coordinator for flume notifications."""

    config_entry: FlumeConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: FlumeConfigEntry,
        client: AsyncFlumeClient,
    ) -> None:
        """Initialize the Coordinator."""
        super().__init__(
            hass,
            config_entry=config_entry,
            name=DOMAIN,
            logger=LOGGER,
            update_interval=NOTIFICATION_SCAN_INTERVAL,
        )
        self.client = client
        self.active_notifications_by_device: dict[str, set[str]] = {}
        self.notifications: list[dict[str, Any]] = []

    @override
    async def _async_update_data(self) -> None:
        """Query flume for notification list."""
        LOGGER.debug("Updating Flume Notification")
        # Get notifications (read or unread), so the list_notifications action
        # can return them all. The related binary sensors (leak detected, high
        # flow) are active only while a matching notification is unread, so
        # reading it in the Flume app turns the sensor off.
        notifications = await _async_call_flume(
            self.client.list_notifications(
                read=None, sort_direction="DESC", limit=NOTIFICATION_LIMIT
            )
        )
        self.notifications = [notification.to_dict() for notification in notifications]
        LOGGER.debug("Notifications %s", self.notifications)

        active_notifications_by_device: dict[str, set[str]] = {}

        for notification in self.notifications:
            if (
                notification.get("read")
                or not notification.get("device_id")
                or not notification.get("extra")
                or "event_rule_name" not in notification["extra"]
            ):
                continue
            device_id = str(notification["device_id"])
            rule = notification["extra"]["event_rule_name"]
            active_notifications_by_device.setdefault(device_id, set()).add(rule)

        self.active_notifications_by_device = active_notifications_by_device
