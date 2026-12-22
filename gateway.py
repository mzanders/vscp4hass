"""Connection to a (u)vscpd daemon, shared by everything in the integration.

The connection stays in the daemon's receive loop. Register reads and writes
are sent as events, and their responses are picked out of the event stream,
so they can be done at any time without a second connection.
"""
import asyncio
import logging
import struct

from .vscp.const import (CLASS_VSCP,
                         EVENT_WHO_IS_THERE,
                         EVENT_EXT_PAGE_READ,
                         EVENT_EXT_PAGE_WRITE,
                         WHO_IS_THERE_ALL)
from .vscp.event import Event
from .vscp.filter import Filter
from .vscp.requests import PageRequest, WhoIsThereCollector
from .vscp.tcp import TCP
from .node import Node

logger = logging.getLogger(__name__)

# a register write carries at most 4 values
WRITE_CHUNK = 4


class DuplicateEvent(Exception):
    pass


class RegisterTimeout(Exception):
    """A node did not answer a register read or write."""


class Gateway(TCP):
    """This class connects to the SWALI VSCP Gateway."""

    request_timeout = 1.0  # seconds to wait for a complete answer
    request_retries = 2    # resends after the first attempt
    scan_window = 1.0      # seconds to collect who's there answers
    scan_rounds = 2        # broadcasts per scan, to fill in lost frames

    def __init__(self, *args, **kwargs):
        """Initialize a Gateway object"""
        super().__init__(*args, **kwargs)

        self.nodes = dict()  # nickname -> node
        self._channel_events = dict()  # (nickname, index, class, type) -> callback
        self._entity_callbacks = {}
        self._pending = []     # (PageRequest, future) waiting for responses
        self._collectors = []  # WhoIsThereCollector during a scan
        self._locks = {}       # nickname -> lock, one request per node at a time

    def register_entity_callback(self, channel_type: str, callback):
        """Register a callback to be fired when new channels are discovered."""
        if channel_type not in self._entity_callbacks:
            self._entity_callbacks[channel_type] = []
        self._entity_callbacks[channel_type].append(callback)

    async def _notify_new_channels(self, node):
        for ch_type, callbacks in self._entity_callbacks.items():
            logger.debug("channel type %s", ch_type)
            for ch in node.get_channels(ch_type):
                if not getattr(ch, "channel_enabled", True):
                    continue

                for cb in callbacks:
                    # platform-provided callback, usually wraps async_add_entities
                    await cb(ch)

    async def sub_ch_event(self, nickname, index, vscp_class, vscp_type, callback):
        key = (nickname, index, vscp_class, vscp_type)
        if key in self._channel_events:
            raise DuplicateEvent
        self._channel_events[key] = callback

    async def _process_event(self, event):
        for request, future in self._pending:
            if request.feed(event) and request.complete and not future.done():
                future.set_result(bytes(request.data))

        for collector in self._collectors:
            collector.feed(event)

        if len(event.data) > 0:
            ch_key = (event.guid.nickname, event.data[0], event.vscp_class, event.vscp_type)
            if ch_key in self._channel_events:
                await self._channel_events[ch_key](event)  # do the callback

    async def start_update(self):
        await self.quitloop()
        flt = Filter(0, 0, 0, 0, 0, 0)
        await self.setmask(flt)
        await self.setfilter(flt)
        await self.clrall()
        await self.rcvloop(self._process_event)

    def _lock(self, nickname):
        return self._locks.setdefault(nickname, asyncio.Lock())

    async def _request(self, request, event):
        """Send event until request is complete; return the collected data."""
        future = asyncio.get_running_loop().create_future()
        entry = (request, future)
        self._pending.append(entry)
        try:
            for attempt in range(1 + self.request_retries):
                await self.send(event)
                try:
                    return await asyncio.wait_for(asyncio.shield(future),
                                                  self.request_timeout)
                except TimeoutError:
                    logger.debug('No complete answer from node %d page %d reg 0x%02X, attempt %d',
                                 request.nickname, request.page, request.reg, attempt + 1)
            raise RegisterTimeout('node {} did not answer for page {} register 0x{:02X}'.format(
                request.nickname, request.page, request.reg))
        finally:
            self._pending.remove(entry)

    async def read_registers(self, nickname, page, reg, count=1):
        """Read count registers (1..256) of a node, return them as bytes."""
        request = PageRequest(nickname, page, reg, count)
        # always 5 bytes: the SWALI firmware relies on the count being present;
        # a count of 0 means 256
        event = Event(vscp_class=CLASS_VSCP, vscp_type=EVENT_EXT_PAGE_READ,
                      data=struct.pack('>BHBB', nickname, page, reg, count & 0xFF))
        async with self._lock(nickname):
            return await self._request(request, event)

    async def write_registers(self, nickname, page, reg, data):
        """Write registers of a node, return the values the node echoed."""
        data = bytes(data)
        if not data or reg + len(data) > 256:
            raise ValueError('register range {}+{} outside the page'.format(reg, len(data)))
        echoed = bytearray()
        async with self._lock(nickname):
            for offset in range(0, len(data), WRITE_CHUNK):
                chunk = data[offset:offset + WRITE_CHUNK]
                request = PageRequest(nickname, page, reg + offset, len(chunk))
                event = Event(vscp_class=CLASS_VSCP, vscp_type=EVENT_EXT_PAGE_WRITE,
                              data=struct.pack('>BHB', nickname, page, reg + offset) + chunk)
                echoed += await self._request(request, event)
        return bytes(echoed)

    async def who_is_there(self, nickname=WHO_IS_THERE_ALL):
        """Ask one node (or all) who's there; return {nickname: (guid, mdf)}."""
        collector = WhoIsThereCollector()
        self._collectors.append(collector)
        try:
            for _ in range(self.scan_rounds):
                await self.send(Event(vscp_class=CLASS_VSCP, vscp_type=EVENT_WHO_IS_THERE,
                                      data=struct.pack('>B', nickname)))
                await asyncio.sleep(self.scan_window)
        finally:
            self._collectors.remove(collector)
        found = collector.results()
        if nickname != WHO_IS_THERE_ALL:
            found = {k: v for k, v in found.items() if k == nickname}
        return found

    async def scan(self):
        """Scan the segment for nodes, build the channel lists"""
        found = await self.who_is_there()
        for nickname, (guid, mdf) in sorted(found.items()):
            if nickname in self.nodes:
                continue
            logger.debug("Found node %s: %s %s", nickname, guid, mdf)
            try:
                node = await Node.new(self, nickname, guid, mdf, self)
            except RegisterTimeout as err:
                logger.warning('Skipping node %d: %s', nickname, err)
                continue
            self.nodes[nickname] = node
            await self._notify_new_channels(node)
