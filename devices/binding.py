"""Bind a switch input to a light: the switch gets the light's zone/subzone.

Replaces the binding mode of swali host/swali_config.
"""
import asyncio
from dataclasses import dataclass

from ..vscp.const import (CLASS_INFORMATION,
                          EVENT_INFORMATION_ON,
                          EVENT_INFORMATION_OFF)
from .channel import BinarySensorChannel

BIND_TIMEOUT = 30  # seconds to wait for a switch to be pressed


@dataclass
class BindResult:
    switch: BinarySensorChannel
    was_enabled: bool
    old_zone: int
    old_subzone: int
    old_name: str


def is_bindable_switch(channel):
    return (isinstance(channel, BinarySensorChannel)
            and channel.has('zone') and channel.has('subzone'))


async def wait_for_switch(gateway, timeout=BIND_TIMEOUT):
    """Return the next switch channel that sends ON or OFF; TimeoutError if none."""
    future = asyncio.get_running_loop().create_future()

    def on_event(event):
        if future.done() or event.vscp_class != CLASS_INFORMATION:
            return
        if event.vscp_type not in (EVENT_INFORMATION_ON, EVENT_INFORMATION_OFF):
            return
        node = gateway.nodes.get(event.guid.nickname)
        if node is None or not event.data:
            return
        channel = node.channels.get(event.data[0])
        if channel is not None and is_bindable_switch(channel):
            future.set_result(channel)

    remove = gateway.add_event_listener(on_event)
    try:
        return await asyncio.wait_for(future, timeout)
    finally:
        remove()


async def bind(switch, light):
    """Give switch the light's zone, subzone and name, and enable it."""
    result = BindResult(switch, switch.enabled, switch.value('zone'),
                        switch.value('subzone'), switch.name)
    await switch.set('zone', light.value('zone'))
    await switch.set('subzone', light.value('subzone'))
    await switch.set('name', light.name)
    await switch.set('enable', True)
    return result
