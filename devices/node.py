"""Node model: a VSCP node and its channels."""
import logging
import re

from ..vscp.const import STD_REG_STD_DEV, STD_REG_FW_VERSION, STD_REG_UID
from .channel import CHANNEL_TYPES, SetRejected
from .profiles import extra_specs

logger = logging.getLogger(__name__)

STD_DEV_HASS = b'HASS\0\0\0\0'
CHANNEL_TYPE_SIZE = 2
MAX_CHANNELS = 256
USER_ID_LENGTH = 5
USER_ID_PATTERN = r'^([0-9A-Fa-f]{2}:){4}[0-9A-Fa-f]{2}$'


def format_user_id(data):
    return ':'.join('{:02X}'.format(b) for b in data)


def parse_user_id(text):
    """'01:02:03:04:05' -> bytes; ValueError for anything else."""
    text = text.strip()
    if not re.match(USER_ID_PATTERN, text):
        raise ValueError('User ID must be 5 hex bytes, like 01:02:03:04:05')
    return bytes(int(part, 16) for part in text.split(':'))


class NodeModel:
    def __init__(self, bus, nickname, guid, mdf, std_device=b'', fw_version=None,
                 user_id=bytes(USER_ID_LENGTH)):
        self.bus = bus  # gateway: read_registers / write_registers / send
        self.nickname = nickname
        self.guid = guid
        self.mdf = mdf
        self.std_device = std_device
        self.fw_version = fw_version
        self.user_id = bytes(user_id)  # user defined, stored on the node
        self.channels = {}  # index -> ChannelModel
        self._listeners = []

    def __repr__(self):
        return '<NodeModel {} {} {}>'.format(self.nickname, self.mdf, self.guid)

    @property
    def is_vscp4hass(self):
        return self.std_device == STD_DEV_HASS

    @classmethod
    async def discover(cls, bus, nickname, guid, mdf):
        """Read a node's identity and, for HASS nodes, all its channels."""
        std = await bus.read_registers(nickname, 0, STD_REG_STD_DEV, len(STD_DEV_HASS))
        fw = await bus.read_registers(nickname, 0, STD_REG_FW_VERSION, 3)
        uid = await bus.read_registers(nickname, 0, STD_REG_UID, USER_ID_LENGTH)
        node = cls(bus, nickname, guid, mdf, std, '{}.{}.{}'.format(*fw), uid)
        if not node.is_vscp4hass:
            return node

        for index in range(MAX_CHANNELS):
            ident = await bus.read_registers(nickname, index, 0, CHANNEL_TYPE_SIZE)
            if ident == b'\0\0':
                break
            channel_cls = CHANNEL_TYPES.get(ident.decode(errors='replace'))
            if channel_cls is None:
                logger.warning('Node %d channel %d: unknown type %r', nickname, index, ident)
                continue
            channel = channel_cls(node, index, extra_specs(mdf, channel_cls.type_id))
            await channel.refresh()
            node.channels[index] = channel
        return node

    def add_listener(self, callback):
        """Call callback() after a node register changes; returns a remover."""
        self._listeners.append(callback)
        return lambda: self._listeners.remove(callback)

    async def set_user_id(self, data):
        """Write the 5 user ID bytes; SetRejected if the node kept others."""
        data = bytes(data)
        if len(data) != USER_ID_LENGTH:
            raise ValueError('User ID must be {} bytes'.format(USER_ID_LENGTH))
        if data == self.user_id:
            return  # unchanged: don't wear the EEPROM
        echo = await self.bus.write_registers(self.nickname, 0, STD_REG_UID, data)
        changed = echo != self.user_id
        self.user_id = echo
        if changed:
            for callback in list(self._listeners):
                callback()
        if echo != data:
            raise SetRejected('Node {}: user ID {} not accepted'.format(
                self.nickname, format_user_id(data)))

    def handle_event(self, event):
        """Pass an event from this node to the channel in data byte 0."""
        if event.data:
            channel = self.channels.get(event.data[0])
            if channel is not None:
                channel.handle_event(event)

    def channels_of(self, channel_cls):
        return [ch for ch in self.channels.values() if isinstance(ch, channel_cls)]
