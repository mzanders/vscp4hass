"""Text settings of a channel (its name)."""
from homeassistant.components.text import TextEntity

from .devices.registers import STRING
from .entity import VscpRegisterEntity, setup_register_entities


async def async_setup_entry(hass, entry, async_add_entities):
    setup_register_entities(hass, entry, async_add_entities, VscpRegisterText, {STRING})


class VscpRegisterText(VscpRegisterEntity, TextEntity):
    def __init__(self, channel, spec):
        super().__init__(channel, spec)
        # the limit is in bytes of UTF-8; the node rejects longer text
        self._attr_native_max = spec.length

    @property
    def native_value(self):
        return self._value

    async def async_set_value(self, value):
        await self._set(value)
