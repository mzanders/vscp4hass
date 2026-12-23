"""The node's nickname, as a diagnostic sensor."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory

from .entity import VscpNodeEntity, setup_node_entities


async def async_setup_entry(hass, entry, async_add_entities):
    setup_node_entities(hass, entry, async_add_entities,
                        lambda node: [VscpNicknameSensor(node)])


class VscpNicknameSensor(VscpNodeEntity, SensorEntity):
    """The node's nickname: its address on the bus."""

    _attr_translation_key = 'nickname'
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, node):
        super().__init__(node, 'nickname')

    @property
    def native_value(self):
        return self._node.nickname
