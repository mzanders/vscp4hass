"""Read-only values: auto-off time remaining, the node's nickname."""
from datetime import timedelta

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory

from .devices.registers import U8, DIAGNOSTIC
from .entity import (VscpNodeEntity, VscpRegisterEntity, setup_node_entities,
                     setup_register_entities)
from .gateway import RegisterTimeout

# these values change on the node without an event, so they are polled; the
# entities are disabled by default to keep the bus quiet
SCAN_INTERVAL = timedelta(seconds=60)


async def async_setup_entry(hass, entry, async_add_entities):
    setup_register_entities(hass, entry, async_add_entities, VscpRegisterSensor, {U8},
                            category=DIAGNOSTIC)
    setup_node_entities(hass, entry, async_add_entities,
                        lambda node: [VscpNicknameSensor(node)])


class VscpNicknameSensor(VscpNodeEntity, SensorEntity):
    """The node's nickname: its address on the bus."""

    _attr_name = 'Nickname'
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, node):
        super().__init__(node, 'nickname')

    @property
    def native_value(self):
        return self._node.nickname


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
