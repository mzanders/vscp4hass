from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.util import slugify

from .devices.channel import BinarySensorChannel
from .entity import VscpChannelEntity, setup_channel_entities


async def async_setup_entry(hass, entry, async_add_entities):
    def factory(channel):
        return [VscpBinarySensor(channel)] if isinstance(channel, BinarySensorChannel) else []

    setup_channel_entities(hass, entry, async_add_entities, factory)


class VscpBinarySensor(VscpChannelEntity, BinarySensorEntity):
    """Representation of an VSCP binary sensor."""

    _attr_name = None  # the channel's device name

    def __init__(self, channel):
        super().__init__(channel)
        self._attr_unique_id = 'BS-{}-{}'.format(channel.node.guid, channel.index)
        # Same ID the entity registry derived from the former (invalid)
        # "binary_sensor.vscp.<guid>.<ch>", so existing entity IDs are kept.
        self.entity_id = 'binary_sensor.{}'.format(
            slugify('vscp.{}.{}'.format(channel.node.guid, channel.index)))

    @property
    def available(self):
        return self._channel.enabled

    @property
    def is_on(self):
        return self._channel.is_on

    @property
    def device_class(self):
        # unknown classes (e.g. 0): no device class, a plain on/off sensor
        return self._channel.device_class
