"""Support for VSCP in HASS."""
import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (EVENT_HOMEASSISTANT_STOP,
                                 CONF_HOST,
                                 CONF_PORT,
                                 CONF_USERNAME,
                                 CONF_PASSWORD)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
import homeassistant.helpers.config_validation as cv
import voluptuous as vol

from .const import (DOMAIN, GATEWAY, SCANNER_TASK, PLATFORMS,
                    SVC_PRIORITY, SVC_TYPE, SVC_CLASS, SVC_DATA)
from .entity import async_add_node_device, async_get_channel_device
from .gateway import Gateway
from .vscp.event import Event

logger = logging.getLogger(__name__)


async def async_do_discovery(gw: Gateway):
    try:
        await gw.scan()
    except Exception:
        logger.exception('VSCP discovery failed')

SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required(SVC_PRIORITY): int,
        vol.Required(SVC_CLASS): int,
        vol.Required(SVC_TYPE): int,
        vol.Required(SVC_DATA): cv.string
    }
)


def _setup_devices(hass, entry, gw):
    """Register a device per node, and keep channel device names in sync."""
    @callback
    def add_node(node):
        async_add_node_device(hass, entry, node)
        for channel in node.channels.values():
            channel.add_listener(_name_follower(hass, entry, channel))

    entry.async_on_unload(gw.add_node_listener(add_node))


def _name_follower(hass, entry, channel):
    """Listener that renames the channel's device when its name register changes."""
    last = [channel.display_name]

    @callback
    def follow():
        if channel.display_name == last[0]:
            return
        last[0] = channel.display_name
        device = async_get_channel_device(hass, entry, channel)
        if device is not None:
            dr.async_get(hass).async_update_child_device(device.id,
                                                         name=channel.display_name)

    return follow


# unique ID endings of entities that are no longer created
REMOVED_ENTITIES = ('-remaining_hours', '-remaining_minutes')


def _remove_old_entities(hass, entry):
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id.endswith(REMOVED_ENTITIES):
            registry.async_remove(entity.entity_id)


# -------------------------------
# Config Entry setup
# -------------------------------
async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    """Set up VSCP via Config Entry (UI)."""
    host = entry.data.get(CONF_HOST)
    port = entry.data.get(CONF_PORT)
    user = entry.data.get(CONF_USERNAME)
    password = entry.data.get(CONF_PASSWORD)

    hass.data.setdefault(DOMAIN, {})

    gw = Gateway(host=host, port=port, user=user, password=password)
    await gw.connect()
    await gw.start_update()
    hass.data[DOMAIN][GATEWAY] = gw

    # Close gracefully on HA stop
    async def on_hass_stop(event):
        await _async_stop(hass)

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, on_hass_stop))

    # Register send_event service
    async def handle_send_event(call):
        await gw.send(
            Event(
                vscp_class=call.data.get(SVC_CLASS),
                vscp_type=call.data.get(SVC_TYPE),
                head=call.data.get(SVC_PRIORITY) * 32,
                data=bytearray([int(x, 0) for x in call.data.get(SVC_DATA).split(",")])
            )
        )

    hass.services.async_register(DOMAIN, "send_event", handle_send_event, SERVICE_SCHEMA)

    _remove_old_entities(hass, entry)
    # node devices first: channel devices refer to them (parent_device_id)
    _setup_devices(hass, entry, gw)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    hass.data[DOMAIN][SCANNER_TASK] = entry.async_create_background_task(
        hass, async_do_discovery(gw), 'vscp discovery')

    return True


async def _async_stop(hass):
    """Stop discovery and close the connection."""
    task = hass.data[DOMAIN].pop(SCANNER_TASK, None)
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    gw = hass.data[DOMAIN].pop(GATEWAY, None)
    if gw:
        await gw.close()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry):
    """Unload VSCP integration (Config Entry)."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await _async_stop(hass)
    hass.services.async_remove(DOMAIN, "send_event")
    return unload_ok
