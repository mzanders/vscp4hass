"""Numeric settings of a channel (zone, subzone, timers)."""
from homeassistant.components.number import NumberEntity, NumberMode

from .devices.registers import U8
from .entity import VscpRegisterEntity, setup_register_entities


async def async_setup_entry(hass, entry, async_add_entities):
    setup_register_entities(hass, entry, async_add_entities, VscpRegisterNumber, {U8})


class VscpRegisterNumber(VscpRegisterEntity, NumberEntity):
    # a box, not a slider: every write ends up in the node's EEPROM
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    def __init__(self, channel, spec):
        super().__init__(channel, spec)
        self._attr_native_min_value = spec.min
        self._attr_native_max_value = spec.max
        self._attr_native_unit_of_measurement = spec.unit

    @property
    def native_value(self):
        return self._value

    async def async_set_native_value(self, value):
        await self._set(int(value))
