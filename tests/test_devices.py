"""Device models against a fake register bus (no daemon, no HA)."""
import asyncio

import pytest

from ..devices.binding import bind, is_bindable_switch
from ..devices.channel import (BinarySensorChannel, LightChannel, SetRejected)
from ..devices.node import NodeModel
from ..devices.registers import RegisterSpec, STRING, ENUM
from ..vscp.const import (CLASS_INFORMATION, EVENT_INFORMATION_ON,
                          EVENT_INFORMATION_OFF, EVENT_INFORMATION_LEVEL)
from ..vscp.event import Event
from ..vscp.guid import Guid
from . import fake_vscpd


class FakeBus:
    """Register access straight on simulated nodes."""

    def __init__(self, *nodes):
        self.sim = {n.nickname: n for n in nodes}
        self.reads = 0
        self.writes = []

    async def read_registers(self, nickname, page, reg, count=1):
        self.reads += 1
        return bytes(self.sim[nickname].read(page, reg + i) for i in range(count))

    async def write_registers(self, nickname, page, reg, data):
        self.writes.append((nickname, page, reg, bytes(data)))
        node = self.sim[nickname]
        for i, value in enumerate(data):
            node.write(page, reg + i, value)
        return bytes(node.read(page, reg + i) for i in range(len(data)))


def run(coro):
    return asyncio.run(coro)


def discover(sim):
    return run(NodeModel.discover(FakeBus(sim), sim.nickname, Guid(sim.guid), sim.mdf.decode()))


def info(nickname, vscp_type, data):
    return Event(vscp_class=CLASS_INFORMATION, vscp_type=vscp_type, data=bytes(data),
                 guid=Guid(bytes(15) + bytes([nickname])))


def test_string_spec():
    spec = RegisterSpec('name', 0x10, STRING, 'Name', length=16)
    assert spec.encode('hall') == b'hall' + bytes(12)
    assert spec.decode(b'hall\0junk' + bytes(7)) == 'hall'
    with pytest.raises(ValueError):
        spec.encode('é' * 9)  # 18 bytes of UTF-8


def test_enum_spec():
    spec = RegisterSpec('t', 0x22, ENUM, 'Type', options=((0, 'a'), (1, 'b')))
    assert spec.value_of('b') == 1 and spec.label_of(0) == 'a'
    assert spec.label_of(7) is None
    with pytest.raises(ValueError):
        spec.encode(2)


def test_discover_paris():
    node = discover(fake_vscpd.paris(3))
    assert node.is_vscp4hass and node.fw_version == '1.2.3'
    assert sorted(node.channels) == list(range(7))
    light = node.channels[2]
    assert isinstance(light, LightChannel)
    assert light.name == 'light 2' and light.value('subzone') == 3
    assert light.supports_flash and not light.supports_brightness
    assert light.has('on_time_hours') and light.read_length == 0x25
    assert light.unique_key.endswith('-2')


def test_discover_beijing():
    node = discover(fake_vscpd.beijing(9))
    switch = node.channels[0]
    assert isinstance(switch, BinarySensorChannel)
    assert is_bindable_switch(switch)
    assert switch.display_name == 'Binary sensor 0'
    assert switch.device_class is None


def test_unknown_mdf_gets_standard_registers_only():
    sim = fake_vscpd.paris(3)
    sim.mdf = b'other_device'
    light = discover(sim).channels[0]
    assert not light.has('on_time_hours') and light.read_length == 0x20


def test_non_hass_node_has_no_channels():
    sim = fake_vscpd.paris(3)
    sim.std[0x1A:0x22] = bytes(8)
    node = discover(sim)
    assert not node.is_vscp4hass and node.channels == {}


def test_set_writes_only_changes_and_notifies():
    sim = fake_vscpd.paris(3)
    node = discover(sim)
    light = node.channels[1]
    calls = []
    light.add_listener(lambda: calls.append(1))
    run(light.set('zone', 1))  # unchanged
    assert node.bus.writes == [] and calls == []
    run(light.set('zone', 7))
    assert sim.channels[1].regs[0x06] == 7 and light.value('zone') == 7
    assert calls == [1]


def test_set_rejected_by_node():
    sim = fake_vscpd.beijing(9)
    switch = discover(sim).channels[0]
    with pytest.raises(SetRejected):
        run(switch.set('class_id', 0x18))  # firmware stops at 0x17
    assert switch.value('class_id') == 0  # cache follows the node


def test_read_only_spec_cannot_be_set():
    light = discover(fake_vscpd.paris(3)).channels[0]
    with pytest.raises(ValueError):
        run(light.set('capabilities', 1))


def test_events_update_state():
    node = discover(fake_vscpd.paris(3))
    light = node.channels[4]
    node.handle_event(info(3, EVENT_INFORMATION_ON, [4, 1, 5]))
    assert light.is_on
    node.handle_event(info(3, EVENT_INFORMATION_LEVEL, [4, 1, 5, 99]))
    assert light.value('brightness') == 99
    node.handle_event(info(3, EVENT_INFORMATION_OFF, [4, 1, 5]))
    assert not light.is_on
    assert not node.channels[3].is_on
    node.handle_event(info(3, EVENT_INFORMATION_ON, [42]))  # no such channel: ignored


def test_bind():
    light_sim, switch_sim = fake_vscpd.paris(3), fake_vscpd.beijing(9)
    bus = FakeBus(light_sim, switch_sim)
    light = run(NodeModel.discover(bus, 3, Guid(light_sim.guid), 'paris_z01')).channels[5]
    switch = run(NodeModel.discover(bus, 9, Guid(switch_sim.guid), 'beijing_z01')).channels[2]
    result = run(bind(switch, light))
    assert not result.was_enabled and result.old_zone == 0
    regs = switch_sim.channels[2].regs
    assert regs[0x03] == 1 and regs[0x20] == 1 and regs[0x21] == 6
    assert regs[0x10:0x17] == b'light 5'
    assert switch.name == 'light 5'


def test_user_id_format():
    from ..devices.node import format_user_id, parse_user_id
    assert format_user_id(b'\x01\x02\xab\x00\xff') == '01:02:AB:00:FF'
    assert parse_user_id(' 01:02:ab:00:FF ') == b'\x01\x02\xab\x00\xff'
    for bad in ('01:02:03:04', '01:02:03:04:05:06', '0102030405', 'zz:02:03:04:05'):
        with pytest.raises(ValueError):
            parse_user_id(bad)


def test_user_id_read_and_set():
    sim = fake_vscpd.paris(3)
    sim.std[0x04:0x09] = b'\x01\x02\x03\x04\x05'
    node = discover(sim)
    assert node.user_id == b'\x01\x02\x03\x04\x05'
    calls = []
    node.add_listener(lambda: calls.append(1))
    run(node.set_user_id(b'\x01\x02\x03\x04\x05'))  # unchanged: no write
    assert node.bus.writes == [] and calls == []
    run(node.set_user_id(b'\xaa\xbb\xcc\xdd\xee'))
    assert sim.std[0x04:0x09] == b'\xaa\xbb\xcc\xdd\xee'
    assert node.user_id == b'\xaa\xbb\xcc\xdd\xee' and calls == [1]


def test_translations_cover_all_entities():
    """translations/en.json has a name (and options) for every config entity."""
    import json
    import pathlib
    from ..devices.channel import CHANNEL_TYPES
    from ..devices.profiles import PROFILES
    from ..devices.registers import CONFIG
    platform = {'bool': 'switch', 'u8': 'number', 'enum': 'select', 'string': 'text'}
    strings = json.loads((pathlib.Path(__file__).parents[1] / 'translations' / 'en.json')
                         .read_text())['entity']
    specs = [s for cls in CHANNEL_TYPES.values() for s in cls.standard_specs]
    specs += [s for profile in PROFILES.values() for extra in profile.values() for s in extra]
    for spec in specs:
        if spec.category != CONFIG or not spec.writable:
            continue
        entry = strings[platform[spec.kind]][spec.name_key]
        assert entry['name'] == spec.label, spec.key
        for _, option in spec.options:
            assert option in entry['state'], (spec.key, option)
    assert strings['button']['bind_switch']['name']
    assert strings['sensor']['nickname']['name']
    assert strings['text']['user_id']['name']


def test_translations_have_the_same_keys():
    import json
    import pathlib

    def keys(tree, prefix=''):
        out = set()
        for key, value in tree.items():
            path = prefix + '/' + key
            out |= keys(value, path) if isinstance(value, dict) else {path}
        return out

    folder = pathlib.Path(__file__).parents[1] / 'translations'
    english = keys(json.loads((folder / 'en.json').read_text()))
    for path in folder.glob('*.json'):
        assert keys(json.loads(path.read_text())) == english, path.name
