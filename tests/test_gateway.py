"""Gateway register access against the fake daemon (no hardware needed)."""
import asyncio

import pytest

from ..gateway import Gateway, RegisterTimeout
from ..vscp.event import Event
from ..vscp.guid import Guid
from ..vscp.const import CLASS_VSCP, EVENT_EXT_PAGE_RESP
from ..vscp.requests import PageRequest
from . import fake_vscpd


def run(coro):
    return asyncio.run(coro)


async def connected(nodes, **kwargs):
    server = await fake_vscpd.FakeVscpd(nodes, **kwargs).start()
    gw = Gateway(host='127.0.0.1', port=server.port)
    gw.request_timeout = 0.2
    gw.scan_window = 0.1
    await gw.connect()
    await gw.start_update()
    return server, gw


async def disconnect(server, gw):
    await gw.close()
    await server.stop()


def resp(nickname, page, reg, values):
    return Event(vscp_class=CLASS_VSCP, vscp_type=EVENT_EXT_PAGE_RESP,
                 data=bytes([0, page >> 8, page & 0xFF, reg]) + bytes(values),
                 guid=Guid(bytes(15) + bytes([nickname])))


def test_page_request_out_of_order_and_filtering():
    req = PageRequest(5, 2, 0x10, 6)
    assert not req.feed(resp(6, 2, 0x10, [1, 2, 3, 4]))  # other node
    assert not req.feed(resp(5, 3, 0x10, [1, 2, 3, 4]))  # other page
    assert req.feed(resp(5, 2, 0x14, [5, 6]))
    assert not req.complete
    assert req.feed(resp(5, 2, 0x10, [1, 2, 3, 4]))
    assert req.complete
    assert bytes(req.data) == bytes([1, 2, 3, 4, 5, 6])


def test_page_request_range_checked():
    with pytest.raises(ValueError):
        PageRequest(1, 0, 0xF0, 0x20)


def test_read_and_write_registers():
    async def body():
        node = fake_vscpd.paris(3)
        server, gw = await connected([node])
        try:
            data = await gw.read_registers(3, 2, 0, 0x25)
            assert data[0:2] == b'LI'
            assert data[0x07] == 3
            assert data[0x10:0x17] == b'light 2'
            assert await gw.read_registers(3, 0, 0x94, 3) == bytes([1, 2, 3])

            echo = await gw.write_registers(3, 2, 0x10, b'kitchen'.ljust(16, b'\0'))
            assert echo == b'kitchen'.ljust(16, b'\0')
            assert node.channels[2].regs[0x10:0x17] == b'kitchen'
            # 16 bytes go out as 4 writes of 4
            writes = [e for e in server.sent if e.vscp_type == 0x26]
            assert [len(e.data) for e in writes] == [8, 8, 8, 8]
            # read-only register: the echo shows what the node kept
            assert await gw.write_registers(3, 2, 0x04, b'\x01') == b'\x08'
        finally:
            await disconnect(server, gw)
    run(body())


def test_lost_frames_are_retried():
    async def body():
        server, gw = await connected([fake_vscpd.paris(3)], drop_rate=0.1, shuffle=True)
        try:
            for page in range(7):
                data = await gw.read_registers(3, page, 0, 0x25)
                assert data[0x10:0x17] == 'light {}'.format(page).encode()
            reads = [e for e in server.sent if e.vscp_type == 0x25]
            assert len(reads) > 7  # some were resent
        finally:
            await disconnect(server, gw)
    run(body())


def test_dead_node_times_out():
    async def body():
        node = fake_vscpd.paris(3)
        node.answer = False
        server, gw = await connected([node])
        try:
            with pytest.raises(RegisterTimeout):
                await gw.read_registers(3, 0, 0, 4)
            assert gw._pending == []
        finally:
            await disconnect(server, gw)
    run(body())


def test_who_is_there_broadcast():
    async def body():
        server, gw = await connected([fake_vscpd.paris(3), fake_vscpd.beijing(9)])
        try:
            found = await gw.who_is_there()
            assert sorted(found) == [3, 9]
            guid, mdf = found[9]
            assert mdf == 'beijing_z01'
            assert guid.guid_d == bytearray(range(0xA0, 0xAF)) + bytearray([9])
        finally:
            await disconnect(server, gw)
    run(body())


def test_concurrent_requests_to_two_nodes():
    async def body():
        server, gw = await connected([fake_vscpd.paris(3), fake_vscpd.beijing(9)])
        try:
            a, b = await asyncio.gather(gw.read_registers(3, 0, 0, 2),
                                        gw.read_registers(9, 0, 0, 2))
            assert (a, b) == (b'LI', b'BS')
        finally:
            await disconnect(server, gw)
    run(body())
