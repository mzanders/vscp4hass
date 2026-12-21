from .channel import Channel
from .const import DOMAIN, SCANNER

from .vscp.const import (CLASS_INFORMATION, EVENT_INFORMATION_ON, EVENT_INFORMATION_OFF)
from .vscp.util import read_reg

from homeassistant.components.binary_sensor import (BinarySensorEntity)
from homeassistant.util import slugify

import logging
logger = logging.getLogger(__name__)

IDENTIFIER = 'BS'

async def async_setup_entry(hass, entry, async_add_entities):
    # Register a callback so nodes can add entities dynamically
    async def add_new_channel(channel):
        logger.debug("Add VSCP BS via discovery: %s", channel._name)
        async_add_entities([channel])

    hass.data[DOMAIN][SCANNER].register_entity_callback(IDENTIFIER, add_new_channel)

    async_add_entities([])

class vscpBinarySensor(BinarySensorEntity, Channel):
    """Representation of an VSCP binary sensor."""
    @classmethod
    async def new(cls, node, channel):
        self = cls()
        self._node = node
        self._channel = channel

        registers = await read_reg(node.bus, node.nickname, channel, 0, 34)
        self._enabled = (registers[0x03] != 0x00)
        self._state = (registers[0x04] != 0x00)
        self._class_id = int(registers[0x05])
        self._name = registers[16:33].decode(errors="ignore").rstrip("\x00")
        # Same ID the entity registry derived from the former (invalid)
        # "binary_sensor.vscp.<guid>.<ch>", so existing entity IDs are kept.
        self.entity_id = "binary_sensor.{}".format(
            slugify("vscp.{}.{}".format(self._node.guid, self._channel)))

        return self

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        await self._node.updater.sub_ch_event(self._node.nickname, self._channel, CLASS_INFORMATION, EVENT_INFORMATION_ON, self._handle_onoff_event)
        await self._node.updater.sub_ch_event(self._node.nickname, self._channel, CLASS_INFORMATION, EVENT_INFORMATION_OFF, self._handle_onoff_event)

    @property
    def is_on(self):
        return self._state

    @classmethod
    def identifier(cls):
        return IDENTIFIER

    @property
    def name(self):
        """Return the display name of this light."""
        return self._name

    # when a node goes offline, we can disable it's channels
    @property
    def available(self):
        return True

    @property
    def unique_id(self):
        return "BS-{}-{}".format(self._node.guid, self._channel)

    @property
    def should_poll(self):
        return False

    async def _handle_onoff_event(self, event):
        self._state = (event.vscp_type == EVENT_INFORMATION_ON)
        self.async_schedule_update_ha_state()

    @property
    def device_class(self):
        class_map = {
            0x01 : 'battery',
            0x02 : 'battery_charging',
            0x03 : 'cold',
            0x04 : 'connectivity',
            0x05 : 'door',
            0x06 : 'garage_door',
            0x07 : 'gas',
            0x08 : 'light',
            0x09 : 'lock',
            0x0A : 'moisture',
            0x0B : 'motion',
            0x0C : 'moving',
            0x0D : 'occupancy',
            0x0E : 'opening',
            0x0F : 'plug',
            0x10 : 'power',
            0x11 : 'presence',
            0x12 : 'problem',
            0x13 : 'safety',
            0x14 : 'smoke',
            0x15 : 'sound',
            0x16 : 'vibration',
            0x17 : 'window',
            0x18 : 'heat'
        }
        # Unknown classes (e.g. 0): no device class, a plain on/off sensor.
        # 'generic' is not a valid BinarySensorDeviceClass.
        return class_map.get(self._class_id)
