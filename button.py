"""'Bind switch' button on every light: the next switch pressed gets the
light's zone, subzone and name."""
import logging

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN, BINDING
from .devices.binding import BIND_TIMEOUT, bind, wait_for_switch
from .devices.channel import LightChannel, SetRejected
from .entity import VscpChannelEntity, setup_channel_entities
from .gateway import RegisterTimeout

logger = logging.getLogger(__name__)

NOTIFICATION_ID = 'vscp_bind'
TITLE = 'VSCP: bind switch'


async def async_setup_entry(hass, entry, async_add_entities):
    def factory(channel):
        return [VscpBindButton(channel, entry)] if isinstance(channel, LightChannel) else []

    setup_channel_entities(hass, entry, async_add_entities, factory)


class VscpBindButton(VscpChannelEntity, ButtonEntity):
    _attr_translation_key = 'bind_switch'
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, channel, entry):
        super().__init__(channel)
        self._entry = entry
        self._attr_unique_id = 'BIND-{}'.format(channel.unique_key)

    def _notify(self, message):
        persistent_notification.async_create(self.hass, message, title=TITLE,
                                             notification_id=NOTIFICATION_ID)

    async def async_press(self):
        if self.hass.data[DOMAIN].get(BINDING):
            raise HomeAssistantError('Already waiting for a switch to bind')
        self.hass.data[DOMAIN][BINDING] = True
        self._notify('Press the wall switch for **{}** within {} seconds.'.format(
            self._channel.display_name, BIND_TIMEOUT))
        # waiting for the press would block the service call: run it apart
        self._entry.async_create_background_task(self.hass, self._bind(), 'vscp bind switch')

    async def _bind(self):
        light = self._channel
        try:
            switch = await wait_for_switch(light.node.bus)
        except TimeoutError:
            self._notify('No switch was pressed for **{}**; nothing changed.'.format(
                light.display_name))
            return
        finally:
            self.hass.data[DOMAIN][BINDING] = False

        logger.debug('Binding %s to %s', switch, light)
        try:
            result = await bind(switch, light)
        except (RegisterTimeout, SetRejected) as err:
            self._notify('Binding switch {} of node {} to **{}** failed: {}'.format(
                switch.index, switch.node.nickname, light.display_name, err))
            return

        message = 'Switch {} of node {} now controls **{}** (zone {}, subzone {}).'.format(
            switch.index, switch.node.nickname, light.display_name,
            light.value('zone'), light.value('subzone'))
        if result.was_enabled:
            message += '\n\nIt was set to zone {}, subzone {} ("{}") before.'.format(
                result.old_zone, result.old_subzone, result.old_name)
        self._notify(message)
