"""Node model: a VSCP node and its channels."""
import logging

from ..vscp.const import STD_REG_STD_DEV, STD_REG_FW_VERSION
from .channel import CHANNEL_TYPES
from .profiles import extra_specs

logger = logging.getLogger(__name__)

STD_DEV_HASS = b'HASS\0\0\0\0'
CHANNEL_TYPE_SIZE = 2
MAX_CHANNELS = 256


class NodeModel:
    def __init__(self, bus, nickname, guid, mdf, std_device=b'', fw_version=None):
        self.bus = bus  # gateway: read_registers / write_registers / send
        self.nickname = nickname
        self.guid = guid
        self.mdf = mdf
        self.std_device = std_device
        self.fw_version = fw_version
        self.channels = {}  # index -> ChannelModel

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
        node = cls(bus, nickname, guid, mdf, std, '{}.{}.{}'.format(*fw))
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

    def handle_event(self, event):
        """Pass an event from this node to the channel in data byte 0."""
        if event.data:
            channel = self.channels.get(event.data[0])
            if channel is not None:
                channel.handle_event(event)

    def channels_of(self, channel_cls):
        return [ch for ch in self.channels.values() if isinstance(ch, channel_cls)]
