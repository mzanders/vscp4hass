"""Vendor registers (0x20 and up) of known devices, keyed by MDF name.

Keep these in sync with the REG_* defines in the SWALI firmware:
swali/src/common/swali/swali_output.c (paris) and swali_input.c (beijing).
Nodes with an unknown MDF get the HASS standard registers only.
"""
from .registers import RegisterSpec, U8, BOOL, ENUM, DIAGNOSTIC

PARIS_LIGHT = (
    RegisterSpec('on_time_hours', 0x20, U8, 'Auto-off hours', writable=True, unit='h'),
    RegisterSpec('on_time_minutes', 0x21, U8, 'Auto-off minutes', writable=True, unit='min'),
    RegisterSpec('remaining_hours', 0x22, U8, 'Auto-off remaining hours',
                 category=DIAGNOSTIC, unit='h'),
    RegisterSpec('remaining_minutes', 0x23, U8, 'Auto-off remaining minutes',
                 category=DIAGNOSTIC, unit='min'),
    RegisterSpec('invert', 0x24, BOOL, 'Invert output', writable=True),
)

BEIJING_SWITCH = (
    RegisterSpec('zone', 0x20, U8, 'Zone', writable=True),
    RegisterSpec('subzone', 0x21, U8, 'Subzone', writable=True),
    RegisterSpec('switch_type', 0x22, ENUM, 'Switch type', writable=True,
                 options=((0, 'pushbutton'), (1, 'toggle'))),
    RegisterSpec('invert', 0x23, BOOL, 'Invert input', writable=True),
    RegisterSpec('turn_on_value', 0x24, ENUM, 'Turn on as', writable=True,
                 options=((0, 'on'), (1, 'fast flash'), (2, 'slow flash'))),
)

PROFILES = {
    'paris_z01': {'LI': PARIS_LIGHT},
    'beijing_z01': {'BS': BEIJING_SWITCH},
}


def extra_specs(mdf, type_id):
    return PROFILES.get(mdf, {}).get(type_id, ())
