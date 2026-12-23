"""Text settings: channel names and the node's user ID."""
from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .devices.node import (USER_ID_LENGTH, USER_ID_PATTERN, format_user_id,
                           parse_user_id)
from .devices.registers import STRING
from .entity import (VscpNodeEntity, VscpRegisterEntity, guarded, setup_node_entities,
                     setup_register_entities)


async def async_setup_entry(hass, entry, async_add_entities):
    setup_register_entities(hass, entry, async_add_entities, VscpRegisterText, {STRING})
    setup_node_entities(hass, entry, async_add_entities, lambda node: [VscpUserIdText(node)])


class VscpUserIdText(VscpNodeEntity, TextEntity):
    """The node's user ID (registers 0x84-0x88), as 5 hex bytes."""

    _attr_translation_key = 'user_id'
    _attr_entity_category = EntityCategory.CONFIG
    _attr_pattern = USER_ID_PATTERN
    _attr_native_min = _attr_native_max = USER_ID_LENGTH * 3 - 1

    def __init__(self, node):
        super().__init__(node, 'user_id')

    @property
    def native_value(self):
        return format_user_id(self._node.user_id)

    async def async_set_value(self, value):
        try:
            data = parse_user_id(value)  # HA already checked the pattern
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await guarded(self._node.set_user_id(data))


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
