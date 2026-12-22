"""On/off settings of a channel (enable, invert)."""
from homeassistant.components.switch import SwitchEntity

from .devices.registers import BOOL
from .entity import VscpRegisterEntity, setup_register_entities


async def async_setup_entry(hass, entry, async_add_entities):
    setup_register_entities(hass, entry, async_add_entities, VscpRegisterSwitch, {BOOL})


class VscpRegisterSwitch(VscpRegisterEntity, SwitchEntity):
    @property
    def is_on(self):
        return self._value

    async def async_turn_on(self, **kwargs):
        await self._set(True)

    async def async_turn_off(self, **kwargs):
        await self._set(False)
