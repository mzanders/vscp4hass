"""Description of the registers of a channel page."""
from dataclasses import dataclass

# kinds of register values
U8 = 'u8'          # plain number 0-255
BOOL = 'bool'      # 0 = off, anything else on
ENUM = 'enum'      # number with a label per value
STRING = 'string'  # NUL padded UTF-8

# what the register is for in Home Assistant
CONFIG = 'config'          # writable setting
INTERNAL = None            # used by the integration itself, not shown


@dataclass(frozen=True)
class RegisterSpec:
    key: str
    offset: int
    kind: str
    label: str
    length: int = 1
    writable: bool = False
    category: str | None = CONFIG
    options: tuple = ()   # ENUM: ((value, option), ...); options are translation keys
    min: int = 0
    max: int = 255
    unit: str | None = None
    translation_key: str | None = None  # when key is used with different names

    @property
    def name_key(self):
        """Key of the entity name in translations/<language>.json."""
        return self.translation_key or self.key

    @property
    def end(self):
        return self.offset + self.length

    def decode(self, raw):
        """Value from the register bytes."""
        if self.kind == STRING:
            return bytes(raw).split(b'\x00', 1)[0].decode(errors='ignore').strip()
        if self.kind == BOOL:
            return raw[0] != 0
        return raw[0]

    def encode(self, value):
        """Register bytes for a value; ValueError if it doesn't fit."""
        if self.kind == STRING:
            data = str(value).strip().encode()
            if len(data) > self.length:
                raise ValueError('{} is at most {} bytes of UTF-8'.format(self.label, self.length))
            return data.ljust(self.length, b'\x00')
        if self.kind == BOOL:
            return b'\x01' if value else b'\x00'
        value = int(value)
        if self.kind == ENUM and value not in dict(self.options):
            raise ValueError('{}: invalid value {}'.format(self.label, value))
        if not self.min <= value <= self.max:
            raise ValueError('{} must be between {} and {}'.format(self.label, self.min, self.max))
        return bytes([value])

    def label_of(self, value):
        """ENUM: the label of a value, None if unknown."""
        return dict(self.options).get(value)

    def value_of(self, label):
        """ENUM: the value for a label."""
        for value, text in self.options:
            if text == label:
                return value
        raise ValueError('{}: invalid option {}'.format(self.label, label))
