channel_reg = {}


class DuplicateIdentifierError(Exception):
    pass


class Channel:
    """Base class for all channel classes to derive from"""
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # todo: check if cls.identifier exist, handle exception accordingly
        if cls.identifier() in channel_reg:
            raise DuplicateIdentifierError()
        channel_reg[cls.identifier()] = cls


# Channel name: registers 0x10-0x1F (16 bytes), NUL-terminated UTF-8.
NAME_REG = 0x10
NAME_LEN = 16


def decode_name(registers):
    """Return the channel name stored in a channel's register page."""
    raw = bytes(registers[NAME_REG:NAME_REG + NAME_LEN])
    return raw.split(b"\x00", 1)[0].decode(errors="ignore").strip()
