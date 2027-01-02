# Flume for Home Assistant, on PyFlumeNG

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)

A drop-in replacement for Home Assistant's built-in
[Flume](https://www.home-assistant.io/integrations/flume) integration that
keeps working after Flume's four-hour access token expires.

It is the built-in integration with its API library swapped from
[PyFlume](https://github.com/ChrisMandich/PyFlume) to
[PyFlumeNG](https://github.com/BookCatKid/PyFlumeNG) 1.0.7. Same domain
(`flume`), same devices, same entities, same unique IDs.

## Why

Flume access tokens last four hours, and the built-in integration does not
renew them reliably through PyFlume. PyFlume has had no release with a fix, and
the fix was not accepted on the Home Assistant side because it belongs in the
library. PyFlumeNG is a maintained fork that handles token renewal.

## What changes compared with the built-in integration

- The access token is renewed with the refresh token shortly before it expires.
- If Flume rejects the refresh token, the integration signs in again with the
  stored password instead of failing.
- If Flume rejects the credentials themselves, Home Assistant asks you to
  re-enter the password. This now also happens while polling, not only at
  startup.
- A Flume outage or timeout is retried. It no longer asks for a new password.
- Requests use PyFlumeNG's async client on Home Assistant's shared HTTP
  session, instead of blocking calls in a thread pool.
- The notification sensors look at the 50 most recent notifications.
- The leak and high flow sensors are on only while a matching notification is
  unread. Reading it in the Flume app turns the sensor off; the built-in
  integration keeps it on until the notification is deleted.

Everything else is unchanged: the seven water usage sensors, the connectivity,
battery, leak and high flow binary sensors, the `flume.list_notifications`
action, and the polling intervals (usage every minute, notifications every five
minutes, device status hourly).

## Requirements

- Home Assistant 2026.12.0 or newer
- A Flume account with a Client ID and Client Secret from
  <https://portal.flumetech.com/settings#token>

## Installation

### HACS

1. In HACS, open the menu in the top right and choose **Custom repositories**.
2. Add `https://github.com/kushalnaik/HA-FlumeNG` with type **Integration**.
3. Find **Flume (PyFlumeNG)** in HACS and download it.
4. Restart Home Assistant.

### Manual

Copy `custom_components/flume` into the `custom_components` folder of your
Home Assistant configuration directory and restart Home Assistant.

## Moving from the built-in integration

Nothing needs to be removed or set up again. After the restart Home Assistant
loads this integration in place of the built-in one, because a custom
integration takes precedence over a built-in integration with the same domain.
Your existing Flume entry, devices, entities, history and saved login are
reused.

If Flume is not set up yet, add it under **Settings > Devices & services >
Add integration > Flume**.

Home Assistant logs a warning at startup that the custom integration `flume`
has not been tested by Home Assistant. That is expected.

## Going back

Remove the integration in HACS (or delete `custom_components/flume`) and
restart. The built-in integration takes over again with the same entry and
entities.

## Rate limit

Flume's Personal API allows 120 requests per hour. One sensor uses about 73 of
them: 60 for usage, 12 for notifications and 1 for device status. An account
with two or more sensors can exceed the limit, as it can with the built-in
integration.

## Development

```shell
uv venv --python 3.14
uv pip install -r requirements_test.txt
.venv/bin/python -m pytest
```

## Credits and license

Derived from the Flume integration in
[Home Assistant Core](https://github.com/home-assistant/core) and licensed
under the Apache License 2.0. See [NOTICE](NOTICE). This project is not
affiliated with Flume, Inc. or Home Assistant.
