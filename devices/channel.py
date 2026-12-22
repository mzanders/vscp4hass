"""Channel models: one register page of a node, with a cache of its registers.

The HASS standard (README) defines registers 0x00-0x1F of each channel type;
device profiles (profiles.py) add the vendor registers from 0x20.
"""
import logging

from ..vscp.const import (CLASS_INFORMATION,
                          EVENT_INFORMATION_ON,
                          EVENT_INFORMATION_OFF,
                          EVENT_INFORMATION_LEVEL)
from .registers import (RegisterSpec, U8, BOOL, ENUM, STRING,
                        CONFIG, INTERNAL)

logger = logging.getLogger(__name__)

NAME_LENGTH = 16
STANDARD_LENGTH = 0x20  # registers defined by the HASS standard

# light capability flags (register 0x04)
CAP_BRIGHTNESS = 0x01
CAP_FLASH = 0x08

ENABLE = RegisterSpec('enable', 0x03, BOOL, 'Enabled', writable=True)
NAME = RegisterSpec('name', 0x10, STRING, 'Name', length=NAME_LENGTH, writable=True)

# binary sensor class IDs (register 0x05) and the HA device class names
BS_CLASSES = (
    (0x00, 'none'), (0x01, 'battery'), (0x02, 'battery_charging'),
    (0x03, 'cold'), (0x04, 'connectivity'), (0x05, 'door'),
    (0x06, 'garage_door'), (0x07, 'gas'), (0x08, 'light'), (0x09, 'lock'),
    (0x0A, 'moisture'), (0x0B, 'motion'), (0x0C, 'moving'),
    (0x0D, 'occupancy'), (0x0E, 'opening'), (0x0F, 'plug'), (0x10, 'power'),
    (0x11, 'presence'), (0x12, 'problem'), (0x13, 'safety'), (0x14, 'smoke'),
    (0x15, 'sound'), (0x16, 'vibration'), (0x17, 'window'), (0x18, 'heat'),
)


class SetRejected(Exception):
    """The node did not keep the value that was written."""


class ChannelModel:
    type_id = None
    type_label = 'Channel'
    standard_specs = ()

    def __init__(self, node, index, extra_specs=()):
        self.node = node
        self.index = index
        self.specs = {spec.key: spec for spec in (*self.standard_specs, *extra_specs)}
        self.read_length = max(STANDARD_LENGTH, *(spec.end for spec in self.specs.values()))
        self._regs = bytearray(self.read_length)
        self._listeners = []

    def __repr__(self):
        return '<{} {}/{} {!r}>'.format(type(self).__name__, self.node.nickname, self.index,
                                        self.name)

    @property
    def unique_key(self):
        """Stable identifier: node GUID and channel index."""
        return '{}-{}'.format(self.node.guid, self.index)

    # -- register cache --------------------------------------------------
    def has(self, key):
        return key in self.specs

    def value(self, key):
        spec = self.specs[key]
        return spec.decode(self._regs[spec.offset:spec.end])

    async def refresh(self, key=None):
        """Read all registers, or those of one spec, from the node."""
        if key is None:
            offset, length = 0, self.read_length
        else:
            spec = self.specs[key]
            offset, length = spec.offset, spec.length
        data = await self.node.bus.read_registers(self.node.nickname, self.index, offset, length)
        self._store(offset, data)

    async def set(self, key, value):
        """Write a value; SetRejected if the node kept something else."""
        spec = self.specs[key]
        if not spec.writable:
            raise ValueError('{} is read-only'.format(spec.label))
        raw = spec.encode(value)
        if raw == bytes(self._regs[spec.offset:spec.end]):
            return  # unchanged: don't wear the EEPROM
        echo = await self.node.bus.write_registers(self.node.nickname, self.index,
                                                   spec.offset, raw)
        self._store(spec.offset, echo)
        if echo != raw:
            raise SetRejected('{} {}: node did not accept {!r}'.format(self.name, spec.label,
                                                                       value))

    def _store(self, offset, data):
        if bytes(self._regs[offset:offset + len(data)]) == bytes(data):
            return
        self._regs[offset:offset + len(data)] = data
        self._notify()

    # -- listeners -------------------------------------------------------
    def add_listener(self, callback):
        """Call callback() after any change; returns a function to remove it."""
        self._listeners.append(callback)
        return lambda: self._listeners.remove(callback)

    def _notify(self):
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                logger.exception('Error in listener of %s', self)

    # -- events ----------------------------------------------------------
    def handle_event(self, event):
        """Update the cache from an event sent by this channel."""

    # -- common registers ------------------------------------------------
    @property
    def enabled(self):
        return self.value('enable')

    @property
    def name(self):
        return self.value('name')

    @property
    def display_name(self):
        return self.name or '{} {}'.format(self.type_label, self.index)


class LightChannel(ChannelModel):
    type_id = 'LI'
    type_label = 'Light'
    standard_specs = (
        ENABLE,
        RegisterSpec('capabilities', 0x04, U8, 'Capabilities', category=INTERNAL),
        RegisterSpec('state', 0x05, U8, 'State', category=INTERNAL),
        RegisterSpec('zone', 0x06, U8, 'Zone', writable=True),
        RegisterSpec('subzone', 0x07, U8, 'Subzone', writable=True),
        RegisterSpec('brightness', 0x08, U8, 'Brightness', category=INTERNAL),
        NAME,
    )

    @property
    def supports_brightness(self):
        return bool(self.value('capabilities') & CAP_BRIGHTNESS)

    @property
    def supports_flash(self):
        return bool(self.value('capabilities') & CAP_FLASH)

    @property
    def is_on(self):
        return self.value('state') != 0  # 2 and 3 are flashing

    def handle_event(self, event):
        if event.vscp_class != CLASS_INFORMATION:
            return
        if event.vscp_type == EVENT_INFORMATION_ON:
            # keep a flashing state, otherwise plain on
            if not self.is_on:
                self._store(self.specs['state'].offset, b'\x01')
        elif event.vscp_type == EVENT_INFORMATION_OFF:
            self._store(self.specs['state'].offset, b'\x00')
        elif event.vscp_type == EVENT_INFORMATION_LEVEL and len(event.data) >= 4:
            # VSCP4HASS layout: index, zone, subzone, level
            self._store(self.specs['brightness'].offset, bytes([event.data[3]]))


class BinarySensorChannel(ChannelModel):
    type_id = 'BS'
    type_label = 'Binary sensor'
    standard_specs = (
        ENABLE,
        RegisterSpec('state', 0x04, U8, 'State', category=INTERNAL),
        RegisterSpec('class_id', 0x05, ENUM, 'Device class', writable=True,
                     options=BS_CLASSES),
        NAME,
    )

    @property
    def is_on(self):
        return self.value('state') != 0

    @property
    def device_class(self):
        """HA device class name, None for none or unknown IDs."""
        label = self.specs['class_id'].label_of(self.value('class_id'))
        return None if label in (None, 'none') else label

    def handle_event(self, event):
        if event.vscp_class != CLASS_INFORMATION:
            return
        if event.vscp_type in (EVENT_INFORMATION_ON, EVENT_INFORMATION_OFF):
            on = event.vscp_type == EVENT_INFORMATION_ON
            self._store(self.specs['state'].offset, b'\x01' if on else b'\x00')


CHANNEL_TYPES = {cls.type_id: cls for cls in (LightChannel, BinarySensorChannel)}
