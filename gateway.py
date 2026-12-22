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
from .devices.node import NodeModel

logger = logging.getLogger(__name__)

# a register write carries at most 4 values
WRITE_CHUNK = 4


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

        self.nodes = dict()  # nickname -> NodeModel
        self._node_listeners = []   # called with each new node
        self._event_listeners = []  # called with every received event
        self._pending = []     # (PageRequest, future) waiting for responses
        self._collectors = []  # WhoIsThereCollector during a scan
        self._locks = {}       # nickname -> lock, one request per node at a time

    def add_node_listener(self, callback):
        """Call callback(node) for every node, known and found later.

        Returns a function that removes the listener.
        """
        self._node_listeners.append(callback)
        for node in list(self.nodes.values()):
            callback(node)
        return lambda: self._node_listeners.remove(callback)

    def add_event_listener(self, callback):
        """Call callback(event) for every received event; returns a remover."""
        self._event_listeners.append(callback)
        return lambda: self._event_listeners.remove(callback)

    def _add_node(self, node):
        self.nodes[node.nickname] = node
        for callback in list(self._node_listeners):
            try:
                callback(node)
            except Exception:
                logger.exception('Error adding node %s', node)

    async def _process_event(self, event):
        for request, future in self._pending:
            if request.feed(event) and request.complete and not future.done():
                future.set_result(bytes(request.data))

        for collector in self._collectors:
            collector.feed(event)

        node = self.nodes.get(event.guid.nickname)
        if node is not None:
            node.handle_event(event)

        for callback in list(self._event_listeners):
            try:
                callback(event)
            except Exception:
                logger.exception('Error in event listener')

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
                node = await NodeModel.discover(self, nickname, guid, mdf)
            except RegisterTimeout as err:
                logger.warning('Skipping node %d: %s', nickname, err)
                continue
            self._add_node(node)
