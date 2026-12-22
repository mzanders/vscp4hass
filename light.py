import logging
import struct

from homeassistant.components.light import (
    ColorMode,
    LightEntity,
    LightEntityFeature
)
from homeassistant.util import slugify

try:
    # HA 2026.12+; the ATTR_* constants are deprecated (removal in 2028.2)
    from homeassistant.components.light import LightServiceArgument
    ATTR_BRIGHTNESS = LightServiceArgument.BRIGHTNESS
    ATTR_FLASH = LightServiceArgument.FLASH
except ImportError:
    from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_FLASH

from .devices.channel import LightChannel
from .entity import VscpChannelEntity, setup_channel_entities
from .vscp.event import Event
from .vscp.const import (
    CLASS_CONTROL,
    EVENT_CONTROL_TURN_ON,
    EVENT_CONTROL_TURN_OFF,
    EVENT_CHANGE_LEVEL,
)

logger = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    def factory(channel):
        return [VscpLight(channel)] if isinstance(channel, LightChannel) else []

    setup_channel_entities(hass, entry, async_add_entities, factory)


class VscpLight(VscpChannelEntity, LightEntity):
    """Representation of a VSCP4HASS Light."""

    _attr_name = None  # the channel's device name

    def __init__(self, channel):
        super().__init__(channel)
        self._attr_unique_id = 'LI-{}-{}'.format(channel.node.guid, channel.index)
        # Same ID the entity registry derived from the former (invalid)
        # "light.vscp.<guid>.<ch>", so existing entity IDs are kept.
        self.entity_id = 'light.{}'.format(
            slugify('vscp.{}.{}'.format(channel.node.guid, channel.index)))

    @property
    def available(self):
        # a disabled channel stays in HA, so it can be enabled again
        return self._channel.enabled

    @property
    def supported_color_modes(self):
        return {self.color_mode}

    @property
    def color_mode(self):
        return ColorMode.BRIGHTNESS if self._channel.supports_brightness else ColorMode.ONOFF

    @property
    def supported_features(self) -> LightEntityFeature:
        features = LightEntityFeature(0)
        if self._channel.supports_flash:
            features |= LightEntityFeature.FLASH
        return features

    @property
    def brightness(self):
        if self._channel.supports_brightness:
            return self._channel.value('brightness')
        return None

    @property
    def is_on(self):
        return self._channel.is_on

    async def _send(self, vscp_type, value):
        # zone and subzone are read at send time, so a change applies at once
        ev = Event(vscp_class=CLASS_CONTROL, vscp_type=vscp_type,
                   data=struct.pack('>BBB', value, self._channel.value('zone'),
                                    self._channel.value('subzone')))
        await self._channel.node.bus.send(ev)

    async def async_turn_on(self, **kwargs):
        """Instruct the light to turn on."""
        logger.debug('Turning on %s', self._channel)
        flash_cmd = {'short': 1, 'long': 2}.get(kwargs.get(ATTR_FLASH), 0)
        await self._send(EVENT_CONTROL_TURN_ON, flash_cmd)

        if self._channel.supports_brightness and ATTR_BRIGHTNESS in kwargs:
            brightness = max(0, min(255, int(kwargs[ATTR_BRIGHTNESS])))
            await self._send(EVENT_CHANGE_LEVEL, brightness)

    async def async_turn_off(self, **kwargs):
        """Instruct the light to turn off."""
        logger.debug('Turning off %s', self._channel)
        await self._send(EVENT_CONTROL_TURN_OFF, 0)
