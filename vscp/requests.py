"""Assembly of multi-frame VSCP protocol responses.

These classes only collect data from events; sending requests and waiting for
the answer is done by the gateway.
"""
from .const import (CLASS_VSCP,
                    EVENT_EXT_PAGE_RESP,
                    EVENT_WHO_IS_THERE_RESPONSE)
from .guid import Guid

# a who's there response is 7 frames of 7 bytes: GUID (16) followed by MDF URL
WHO_IS_THERE_FRAMES = 7
WHO_IS_THERE_FRAME_LEN = 7


class PageRequest:
    """Collects the EXTENDED_PAGE_RESPONSE frames for one register range.

    The node answers a read (and echoes a write) with frames carrying
    [index, page MSB, page LSB, first register, up to 4 values].
    """

    def __init__(self, nickname, page, reg, count):
        if not 1 <= count <= 256 - reg:
            raise ValueError('register range {}+{} outside the page'.format(reg, count))
        self.nickname = nickname
        self.page = page
        self.reg = reg
        self.count = count
        self.data = bytearray(count)
        self._missing = set(range(count))

    @property
    def complete(self):
        return not self._missing

    def feed(self, event):
        """Take the values from a matching response; return True if it matched."""
        if event.vscp_class != CLASS_VSCP or event.vscp_type != EVENT_EXT_PAGE_RESP:
            return False
        if event.guid.nickname != self.nickname or len(event.data) < 4:
            return False
        if (event.data[1] << 8 | event.data[2]) != self.page:
            return False
        offset = event.data[3] - self.reg
        matched = False
        for i, value in enumerate(event.data[4:]):
            idx = offset + i
            if 0 <= idx < self.count:
                self.data[idx] = value
                self._missing.discard(idx)
                matched = True
        return matched


class WhoIsThereCollector:
    """Collects who's there responses from any number of nodes."""

    def __init__(self):
        self._frames = {}  # nickname -> {frame index: 7 bytes}

    def feed(self, event):
        if event.vscp_class != CLASS_VSCP or event.vscp_type != EVENT_WHO_IS_THERE_RESPONSE:
            return False
        nickname = event.guid.nickname
        if nickname is None or len(event.data) != 1 + WHO_IS_THERE_FRAME_LEN:
            return False
        index = event.data[0]
        if index >= WHO_IS_THERE_FRAMES:
            return False
        self._frames.setdefault(nickname, {})[index] = bytes(event.data[1:])
        return True

    def results(self):
        """Return {nickname: (Guid, mdf)} for every node that sent all frames."""
        found = {}
        for nickname, frames in self._frames.items():
            if len(frames) != WHO_IS_THERE_FRAMES:
                continue
            raw = b''.join(frames[i] for i in range(WHO_IS_THERE_FRAMES))
            guid = Guid(bytes(reversed(raw[0:16])))
            mdf = raw[16:].split(b'\0')[0].decode(errors='replace')
            found[nickname] = (guid, mdf)
        return found
