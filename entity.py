"""Shared entity code: devices, listeners, and platform setup from specs."""
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import ChildDeviceInfo, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, GATEWAY
from .devices.channel import SetRejected
from .devices.registers import CONFIG, DIAGNOSTIC
from .gateway import RegisterTimeout


def node_identifier(node):
    return (DOMAIN, str(node.guid))


def channel_identifier(channel):
    return (DOMAIN, channel.unique_key)


def async_add_node_device(hass, entry, node):
    """Register the node's device; channels are child devices of it."""
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={node_identifier(node)},
        name='{} ({})'.format(node.mdf, node.nickname),
        manufacturer='VSCP',
        model=node.mdf,
        sw_version=node.fw_version,
        serial_number=str(node.guid))


def async_get_channel_device(hass, entry, channel):
    return dr.async_get(hass).async_get_child_device_by_identifier(
        channel_identifier(channel), entry.entry_id)


def setup_channel_entities(hass, entry, async_add_entities, factory):
    """Add the entities factory(channel) returns for every channel of every node."""
    gateway = hass.data[DOMAIN][GATEWAY]

    def add_node(node):
        parent = dr.async_get(hass).async_get_device_by_identifier(
            node_identifier(node), entry.entry_id)
        entities = []
        for channel in node.channels.values():
            entities.extend(factory(channel))
        for entity in entities:
            entity.parent_device_id = parent.id
        if entities:
            async_add_entities(entities)

    entry.async_on_unload(gateway.add_node_listener(add_node))


def setup_node_entities(hass, entry, async_add_entities, factory):
    """Add the entities factory(node) returns for every node."""
    gateway = hass.data[DOMAIN][GATEWAY]

    def add_node(node):
        entities = factory(node)
        if entities:
            async_add_entities(entities)

    entry.async_on_unload(gateway.add_node_listener(add_node))


def setup_register_entities(hass, entry, async_add_entities, entity_cls, kinds,
                            category=CONFIG):
    """Add an entity_cls for every spec of one of these kinds and category."""
    def factory(channel):
        return [entity_cls(channel, spec) for spec in channel.specs.values()
                if spec.kind in kinds and spec.category == category
                and spec.writable == (category == CONFIG)]

    setup_channel_entities(hass, entry, async_add_entities, factory)


async def guarded(coro):
    """Run a register access; turn failures into errors HA shows to the user."""
    try:
        return await coro
    except (RegisterTimeout, SetRejected, ValueError) as err:
        raise HomeAssistantError(str(err)) from err


class VscpNodeEntity(Entity):
    """An entity of a node itself (not of one of its channels)."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, node, key):
        self._node = node
        self._attr_unique_id = 'NODE-{}-{}'.format(node.guid, key)
        self._attr_device_info = DeviceInfo(identifiers={node_identifier(node)})

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self._node.add_listener(self.async_write_ha_state))


class VscpChannelEntity(Entity):
    """An entity of one channel; updates when the channel's registers change."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    parent_device_id = None  # the node's device, set before the entity is added

    def __init__(self, channel):
        self._channel = channel

    @property
    def device_info(self):
        return ChildDeviceInfo(identifiers={channel_identifier(self._channel)},
                               name=self._channel.display_name,
                               parent_device_id=self.parent_device_id)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self._channel.add_listener(self.async_write_ha_state))


class VscpRegisterEntity(VscpChannelEntity):
    """An entity for one register of a channel (a RegisterSpec)."""

    def __init__(self, channel, spec):
        super().__init__(channel)
        self._spec = spec
        self._attr_name = spec.label
        self._attr_unique_id = 'REG-{}-{}'.format(channel.unique_key, spec.key)
        self._attr_entity_category = (EntityCategory.DIAGNOSTIC if spec.category == DIAGNOSTIC
                                      else EntityCategory.CONFIG)

    @property
    def _value(self):
        return self._channel.value(self._spec.key)

    async def _set(self, value):
        await guarded(self._channel.set(self._spec.key, value))
