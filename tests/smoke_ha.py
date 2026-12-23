"""Smoke test on a real HA core instance, without the test harness.

pytest-homeassistant-custom-component pins one HA version; use this to check
a newer HA (in a venv with only homeassistant installed):

    python tests/smoke_ha.py .
"""
import asyncio
import pathlib
import sys
import tempfile

import homeassistant  # noqa: F401  (must come first: aliases httpx)
from homeassistant import bootstrap, core, config_entries
from homeassistant import loader as ha_loader
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component

repo = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(repo.parent))
import importlib  # noqa: E402
fake_vscpd = importlib.import_module(repo.name + '.tests.fake_vscpd')

GUID = ':'.join('{:02X}'.format(b) for b in range(0xA0, 0xAF))


def guid(n):
    return '{}:{:02X}'.format(GUID, n)


async def until(cond, timeout=3.0):
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError('condition not met')


async def main():
    cfg = pathlib.Path(tempfile.mkdtemp(prefix='vscp-smoke-'))
    (cfg / 'custom_components').mkdir()
    import shutil
    shutil.copytree(repo, cfg / 'custom_components' / 'vscp',
                    ignore=shutil.ignore_patterns('.git', 'venv', '__pycache__'))

    paris, beijing = fake_vscpd.paris(3), fake_vscpd.beijing(9)
    server = await fake_vscpd.FakeVscpd([paris, beijing]).start()

    hass = core.HomeAssistant(str(cfg))
    ha_loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await bootstrap.async_load_base_functionality(hass)
    await async_process_ha_core_config(hass, {'time_zone': 'UTC'})
    assert await async_setup_component(hass, 'homeassistant', {})
    assert await async_setup_component(hass, 'persistent_notification', {})
    await hass.async_start()

    result = await hass.config_entries.flow.async_init(
        'vscp', context={'source': 'user'},
        data={'host': '127.0.0.1', 'port': server.port, 'username': '', 'password': ''})
    print('flow result:', result['type'])
    assert (await ha_loader.async_get_integration(hass, 'vscp')).has_branding
    entry = hass.config_entries.async_entries('vscp')[0]
    await hass.async_block_till_done(wait_background_tasks=True)

    ents = er.async_get(hass)
    eid = lambda d, u: ents.async_get_entity_id(d, 'vscp', u)  # noqa: E731
    light = eid('light', 'LI-{}-2'.format(guid(3)))
    print('light', light, hass.states.get(light).state,
          hass.states.get(light).attributes.get('friendly_name'))

    devs = dr.async_get(hass)
    node = devs.async_get_device_by_identifier(('vscp', guid(3)), entry.entry_id)
    child = devs.async_get_child_device_by_identifier(('vscp', guid(3) + '-2'), entry.entry_id)
    assert child.parent_device_id == node.id
    assert node.serial_number == guid(3)
    assert hass.states.get(eid('sensor', 'NODE-{}-nickname'.format(guid(3)))).state == '3'
    user_id = eid('text', 'NODE-{}-user_id'.format(guid(3)))
    await hass.services.async_call('text', 'set_value',
                                   {'entity_id': user_id, 'value': '01:02:03:04:05'},
                                   blocking=True)
    assert paris.std[0x04:0x09] == bytes([1, 2, 3, 4, 5])
    print('devices ok:', node.name, '/', child.name)

    zone = eid('number', 'REG-{}-2-zone'.format(guid(3)))
    await hass.services.async_call('number', 'set_value', {'entity_id': zone, 'value': 12},
                                   blocking=True)
    assert paris.channels[2].regs[0x06] == 12
    assert hass.states.get(zone).attributes['friendly_name'] == 'light 2 VSCP zone'

    name = eid('text', 'REG-{}-4-name'.format(guid(9)))
    await hass.services.async_call('text', 'set_value', {'entity_id': name, 'value': 'hall'},
                                   blocking=True)
    await until(lambda: devs.async_get_child_device_by_identifier(
        ('vscp', guid(9) + '-4'), entry.entry_id).name == 'hall')

    button = eid('button', 'BIND-{}-5'.format(guid(3)))
    await hass.services.async_call('button', 'press', {'entity_id': button}, blocking=True)
    server.broadcast([beijing.press(7)])
    await until(lambda: beijing.channels[7].regs[0x03] == 1)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert beijing.channels[7].regs[0x10:0x17] == b'light 5'
    print('config writes and binding ok')

    server.broadcast([paris.event(0x14, 0x03, [2, 12, 3])])
    await until(lambda: hass.states.get(light).state == 'on')
    print('light follows events ok')

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_stop()
    await server.stop()
    print('SMOKE OK')


asyncio.run(main())
