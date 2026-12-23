"""The integration in a test HA instance, against the fake daemon."""
import asyncio

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from . import fake_vscpd

pytestmark = pytest.mark.usefixtures('socket_enabled', 'auto_enable_custom_integrations')

GUID = ':'.join('{:02X}'.format(b) for b in range(0xA0, 0xAF))


def guid(nickname):
    return '{}:{:02X}'.format(GUID, nickname)


async def until(condition, timeout=2.0):
    for _ in range(int(timeout / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError('condition not met')


@pytest.fixture
async def setup(hass, monkeypatch):
    from custom_components.vscp.gateway import Gateway
    monkeypatch.setattr(Gateway, 'scan_window', 0.05)
    monkeypatch.setattr(Gateway, 'request_timeout', 0.2)
    paris, beijing = fake_vscpd.paris(3), fake_vscpd.beijing(9)
    server = await fake_vscpd.FakeVscpd([paris, beijing]).start()
    entry = MockConfigEntry(domain='vscp', data={'host': '127.0.0.1', 'port': server.port,
                                                 'username': '', 'password': ''})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    yield hass, server, paris, beijing
    assert await hass.config_entries.async_unload(entry.entry_id)
    await server.stop()


def entity_id(hass, domain, unique_id):
    eid = er.async_get(hass).async_get_entity_id(domain, 'vscp', unique_id)
    assert eid, unique_id
    return eid


def reg_entity(hass, domain, nickname, index, key):
    return entity_id(hass, domain, 'REG-{}-{}-{}'.format(guid(nickname), index, key))


async def test_entities_keep_ids(setup):
    hass, *_ = setup
    light = entity_id(hass, 'light', 'LI-{}-2'.format(guid(3)))
    assert light == 'light.vscp_{}_2'.format(guid(3).lower().replace(':', '_'))
    state = hass.states.get(light)
    assert state.state == 'off'
    assert state.attributes['friendly_name'] == 'light 2'
    assert hass.states.get(entity_id(hass, 'binary_sensor', 'BS-{}-0'.format(guid(9))))


async def test_devices(setup):
    hass, *_ = setup
    registry = dr.async_get(hass)
    entry_id = hass.config_entries.async_entries('vscp')[0].entry_id
    node = registry.async_get_device_by_identifier(('vscp', guid(3)), entry_id)
    assert node.model == 'paris_z01' and node.sw_version == '1.2.3'
    channel = registry.async_get_child_device_by_identifier(
        ('vscp', '{}-2'.format(guid(3))), entry_id)
    assert channel.name == 'light 2' and channel.parent_device_id == node.id
    assert node.serial_number == guid(3)


async def test_node_entities(setup):
    hass, _, paris, _ = setup
    nickname = entity_id(hass, 'sensor', 'NODE-{}-nickname'.format(guid(3)))
    assert hass.states.get(nickname).state == '3'
    user_id = entity_id(hass, 'text', 'NODE-{}-user_id'.format(guid(3)))
    assert hass.states.get(user_id).state == '00:00:00:00:00'
    await hass.services.async_call('text', 'set_value', {
        'entity_id': user_id, 'value': '01:02:ab:cd:ef'}, blocking=True)
    assert paris.std[0x04:0x09] == b'\x01\x02\xab\xcd\xef'
    assert hass.states.get(user_id).state == '01:02:AB:CD:EF'
    with pytest.raises(Exception):  # rejected by the pattern
        await hass.services.async_call('text', 'set_value', {
            'entity_id': user_id, 'value': '01:02'}, blocking=True)


async def test_light_follows_events_and_sends_zone(setup):
    hass, server, paris, _ = setup
    light = entity_id(hass, 'light', 'LI-{}-2'.format(guid(3)))
    server.broadcast([paris.event(0x14, 0x03, [2, 1, 3])])
    await until(lambda: hass.states.get(light).state == 'on')

    await hass.services.async_call('number', 'set_value', {
        'entity_id': reg_entity(hass, 'number', 3, 2, 'zone'), 'value': 12}, blocking=True)
    assert paris.channels[2].regs[0x06] == 12
    zone = hass.states.get(reg_entity(hass, 'number', 3, 2, 'zone'))
    assert zone.attributes['friendly_name'] == 'light 2 VSCP zone'  # from en.json
    await hass.services.async_call('light', 'turn_off', {'entity_id': light}, blocking=True)
    # a plain send has no answer to wait for
    await until(lambda: server.sent[-1].vscp_class == 0x1E)
    sent = server.sent[-1]
    assert (sent.vscp_class, sent.vscp_type, list(sent.data)) == (0x1E, 0x06, [0, 12, 3])


async def test_switch_config(setup):
    hass, server, _, beijing = setup
    sensor = entity_id(hass, 'binary_sensor', 'BS-{}-4'.format(guid(9)))
    assert hass.states.get(sensor).state == 'unavailable'  # disabled channel
    await hass.services.async_call('switch', 'turn_on', {
        'entity_id': reg_entity(hass, 'switch', 9, 4, 'enable')}, blocking=True)
    assert beijing.channels[4].regs[0x03] == 1
    assert hass.states.get(sensor).state == 'off'

    await hass.services.async_call('select', 'select_option', {
        'entity_id': reg_entity(hass, 'select', 9, 4, 'class_id'), 'option': 'door'},
        blocking=True)
    assert hass.states.get(sensor).attributes['device_class'] == 'door'
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call('select', 'select_option', {
            'entity_id': reg_entity(hass, 'select', 9, 4, 'class_id'), 'option': 'heat'},
            blocking=True)

    await hass.services.async_call('text', 'set_value', {
        'entity_id': reg_entity(hass, 'text', 9, 4, 'name'), 'value': 'hall door'},
        blocking=True)
    assert beijing.channels[4].regs[0x10:0x19] == b'hall door'
    device = dr.async_get(hass).async_get_child_device_by_identifier(
        ('vscp', '{}-4'.format(guid(9))), hass.config_entries.async_entries('vscp')[0].entry_id)
    assert device.name == 'hall door'


async def test_bind_switch(setup):
    hass, server, _, beijing = setup
    button = entity_id(hass, 'button', 'BIND-{}-5'.format(guid(3)))
    await hass.services.async_call('button', 'press', {'entity_id': button}, blocking=True)
    server.broadcast([beijing.press(7)])
    await until(lambda: beijing.channels[7].regs[0x03] == 1)
    await hass.async_block_till_done(wait_background_tasks=True)
    regs = beijing.channels[7].regs
    assert (regs[0x20], regs[0x21]) == (1, 6)
    assert regs[0x10:0x17] == b'light 5'


async def test_removed_entities_are_cleaned_up(hass, monkeypatch):
    from custom_components.vscp.gateway import Gateway
    monkeypatch.setattr(Gateway, 'scan_window', 0.05)
    server = await fake_vscpd.FakeVscpd([fake_vscpd.paris(3)]).start()
    entry = MockConfigEntry(domain='vscp', data={'host': '127.0.0.1', 'port': server.port,
                                                 'username': '', 'password': ''})
    entry.add_to_hass(hass)
    old = er.async_get(hass).async_get_or_create(
        'sensor', 'vscp', 'REG-{}-0-remaining_hours'.format(guid(3)), config_entry=entry)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert er.async_get(hass).async_get(old.entity_id) is None
    assert entity_id(hass, 'light', 'LI-{}-0'.format(guid(3)))
    assert await hass.config_entries.async_unload(entry.entry_id)
    await server.stop()
