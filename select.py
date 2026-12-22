"""Settings with a fixed set of values (device class, switch type, ...)."""
from homeassistant.components.select import SelectEntity

from .devices.registers import ENUM
from .entity import VscpRegisterEntity, setup_register_entities


async def async_setup_entry(hass, entry, async_add_entities):
    setup_register_entities(hass, entry, async_add_entities, VscpRegisterSelect, {ENUM})


class VscpRegisterSelect(VscpRegisterEntity, SelectEntity):
    def __init__(self, channel, spec):
        super().__init__(channel, spec)
        self._attr_options = [label for _, label in spec.options]

    @property
    def current_option(self):
        return self._spec.label_of(self._value)  # None for an unknown value

    async def async_select_option(self, option):
        # HA only passes options from _attr_options
        await self._set(self._spec.value_of(option))
