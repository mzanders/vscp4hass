"""Read-only values of a channel (auto-off time remaining)."""
from datetime import timedelta

from homeassistant.components.sensor import SensorEntity

from .devices.registers import U8, DIAGNOSTIC
from .entity import VscpRegisterEntity, setup_register_entities
from .gateway import RegisterTimeout

# these values change on the node without an event, so they are polled; the
# entities are disabled by default to keep the bus quiet
SCAN_INTERVAL = timedelta(seconds=60)


async def async_setup_entry(hass, entry, async_add_entities):
    setup_register_entities(hass, entry, async_add_entities, VscpRegisterSensor, {U8},
                            category=DIAGNOSTIC)


class VscpRegisterSensor(VscpRegisterEntity, SensorEntity):
    _attr_should_poll = True
    _attr_entity_registry_enabled_default = False

    def __init__(self, channel, spec):
        super().__init__(channel, spec)
        self._attr_native_unit_of_measurement = spec.unit

    @property
    def native_value(self):
        return self._value

    async def async_update(self):
        try:
            await self._channel.refresh(self._spec.key)
            self._attr_available = True
        except RegisterTimeout:
            self._attr_available = False
