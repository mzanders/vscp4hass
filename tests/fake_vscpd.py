"""A minimal stand-in for (u)vscpd with simulated SWALI nodes, for tests.

Implements the TCP commands the integration uses (USER, PASS, NOOP, SEND,
RETR, CLRA, SFLT, SMSK, RCVLOOP, QUITLOOP, QUIT) and nodes that answer
who's there, EXTENDED_PAGE_READ and EXTENDED_PAGE_WRITE the way the SWALI
firmware does (swali/src/common/vscp/vscp.c). Filters are accepted but not
applied: every client gets every event.
"""
import asyncio
import random

from ..vscp.const import (CLASS_VSCP, CLASS_INFORMATION,
                          EVENT_WHO_IS_THERE, EVENT_WHO_IS_THERE_RESPONSE,
                          EVENT_EXT_PAGE_READ, EVENT_EXT_PAGE_WRITE,
                          EVENT_EXT_PAGE_RESP,
                          EVENT_INFORMATION_ON, EVENT_INFORMATION_OFF)
from ..vscp.event import Event
from ..vscp.guid import Guid

STD_DEV_HASS = b'HASS\0\0\0\0'


class SimChannel:
    """One register page. write_rules: reg -> validator(value) -> bool."""

    def __init__(self, ident, regs, writable, validators=None):
        self.regs = bytearray(256)
        self.regs[0:2] = ident
        for reg, value in regs.items():
            self.regs[reg] = value
        self.writable = set(writable)
        self.validators = validators or {}

    def write(self, reg, value):
        if reg in self.writable and self.validators.get(reg, lambda v: True)(value):
            self.regs[reg] = value


class SimNode:
    def __init__(self, nickname, mdf, channels, fw=(1, 2, 3), std_dev=STD_DEV_HASS):
        self.nickname = nickname
        self.guid = bytes(range(0xA0, 0xAF)) + bytes([nickname])
        self.mdf = mdf.encode()
        self.channels = channels
        self.std = bytearray(128)  # registers 0x80-0xFF, the same on every page
        self.std[0x94 - 0x80:0x97 - 0x80] = bytes(fw)
        self.std[0x9A - 0x80:0xA2 - 0x80] = std_dev
        self.std[0xD0 - 0x80:0xE0 - 0x80] = self.guid
        self.answer = True  # False: a dead node

    def read(self, page, reg):
        if reg >= 0x80:
            return self.std[reg - 0x80]
        if page < len(self.channels):
            return self.channels[page].regs[reg]
        return 0

    def write(self, page, reg, value):
        if 0x84 <= reg < 0x89:  # user ID, the same on every page
            self.std[reg - 0x80] = value
        elif reg < 0x80 and page < len(self.channels):
            self.channels[page].write(reg, value)

    def event(self, vscp_class, vscp_type, data):
        return Event(vscp_class=vscp_class, vscp_type=vscp_type, data=bytes(data),
                     guid=Guid(bytes(15) + bytes([self.nickname])))

    def handle(self, ev):
        """Return the events this node sends in answer to ev."""
        if not self.answer or ev.vscp_class != CLASS_VSCP:
            return []
        d = ev.data
        if ev.vscp_type == EVENT_WHO_IS_THERE and len(d) == 1 and d[0] in (self.nickname, 0xFF):
            raw = bytes(reversed(self.guid)) + self.mdf.ljust(33, b'\0')[:33]
            return [self.event(CLASS_VSCP, EVENT_WHO_IS_THERE_RESPONSE,
                               bytes([i]) + raw[i * 7:i * 7 + 7]) for i in range(7)]
        if ev.vscp_type == EVENT_EXT_PAGE_READ and len(d) >= 4 and d[0] == self.nickname:
            page = d[1] << 8 | d[2]
            count = (d[4] or 256) if len(d) > 4 else 1
            out = []
            for index, start in enumerate(range(0, count, 4)):
                n = min(4, count - start)
                reg = (d[3] + start) & 0xFF
                values = [self.read(page, (reg + i) & 0xFF) for i in range(n)]
                out.append(self.event(CLASS_VSCP, EVENT_EXT_PAGE_RESP,
                                      bytes([index & 0xFF, d[1], d[2], reg]) + bytes(values)))
            return out
        if ev.vscp_type == EVENT_EXT_PAGE_WRITE and len(d) >= 5 and d[0] == self.nickname:
            page = d[1] << 8 | d[2]
            values = []
            for i, value in enumerate(d[4:]):
                self.write(page, d[3] + i, value)
                values.append(self.read(page, d[3] + i))
            return [self.event(CLASS_VSCP, EVENT_EXT_PAGE_RESP,
                               bytes([0, d[1], d[2], d[3]]) + bytes(values))]
        return []

    def press(self, index, on=True):
        """A switch input changes: send INFORMATION ON/OFF like beijing does."""
        ch = self.channels[index]
        return self.event(CLASS_INFORMATION,
                          EVENT_INFORMATION_ON if on else EVENT_INFORMATION_OFF,
                          [index, ch.regs[0x20], ch.regs[0x21]])


def _name(text):
    return {0x10 + i: b for i, b in enumerate(text.encode()[:16])}


def paris(nickname, count=7):
    """paris_z01: light outputs (swali_output.c)."""
    channels = []
    for i in range(count):
        regs = {0x03: 1, 0x04: 0x08, 0x06: 1, 0x07: i + 1, **_name('light {}'.format(i))}
        channels.append(SimChannel(b'LI', regs,
                                   writable={0x03, 0x05, 0x06, 0x07, 0x20, 0x21, 0x24,
                                             *range(0x10, 0x20)}))
    return SimNode(nickname, 'paris_z01', channels)


def beijing(nickname, count=10):
    """beijing_z01: switch inputs (swali_input.c)."""
    channels = []
    for i in range(count):
        channels.append(SimChannel(b'BS', {0x05: 0},
                                   writable={0x03, 0x05, 0x20, 0x21, 0x22, 0x23, 0x24,
                                             *range(0x10, 0x20)},
                                   validators={0x05: lambda v: v <= 0x17}))
    return SimNode(nickname, 'beijing_z01', channels)


class FakeVscpd:
    def __init__(self, nodes, drop_rate=0.0, shuffle=False, seed=1):
        self.nodes = nodes
        self.drop_rate = drop_rate
        self.shuffle = shuffle
        self.random = random.Random(seed)
        self.clients = []
        self.sent = []  # every event a client sent
        self.server = None
        self.port = None

    async def start(self):
        self.server = await asyncio.start_server(self._client, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        for client in list(self.clients):
            client.writer.close()
        self.server.close()
        await self.server.wait_closed()

    def broadcast(self, events):
        events = [e for e in events if self.random.random() >= self.drop_rate]
        if self.shuffle:
            self.random.shuffle(events)
        for client in self.clients:
            client.deliver(events)

    async def _client(self, reader, writer):
        client = _Client(writer)
        self.clients.append(client)
        try:
            client.line('Welcome to the fake VSCP daemon')
            client.line('+OK')
            while True:
                try:
                    raw = await reader.readline()
                except ConnectionError:  # the client closed without QUIT
                    break
                if not raw:
                    break
                cmd, _, arg = raw.decode().strip().partition(' ')
                cmd = cmd.upper()
                if cmd == 'SEND':
                    ev = Event.from_string(arg)
                    self.sent.append(ev)
                    client.line('+OK - Event sent.')
                    answers = []
                    for node in self.nodes:
                        answers += node.handle(ev)
                    self.broadcast(answers)
                elif cmd == 'RETR':
                    n = int(arg or 1)
                    events, client.queue = client.queue[:n], client.queue[n:]
                    for ev in events:
                        client.line(repr(ev))
                    client.line('+OK' if events else '-OK - No event(s) available')
                elif cmd == 'CLRA':
                    client.queue.clear()
                    client.line('+OK - All events cleared.')
                elif cmd == 'RCVLOOP':
                    client.loop = True
                    client.line('+OK - RCVLOOP')
                    client.deliver([])
                elif cmd == 'QUITLOOP':
                    client.loop = False
                    client.line('+OK - Quit receive loop.')
                elif cmd == 'QUIT':
                    client.line('+OK - Connection closed.')
                    break
                else:  # USER, PASS, NOOP, SFLT, SMSK
                    client.line('+OK')
                await writer.drain()
        finally:
            self.clients.remove(client)
            writer.close()


class _Client:
    def __init__(self, writer):
        self.writer = writer
        self.loop = False
        self.queue = []

    def line(self, text):
        self.writer.write((text + '\r\n').encode())

    def deliver(self, events):
        self.queue += events
        if self.loop:
            for ev in self.queue:
                self.line(repr(ev))
            self.queue = []
