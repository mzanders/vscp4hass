# TODO

Features that typical on/off light and switch integrations offer, and that are
missing here. Roughly in order of priority.

## 1. Connection and availability

- [ ] **No reconnect; busy loop when the connection drops.** In `vscp/tcp.py`
      `rcv_task`, `readline()` returns `b''` forever after the daemon closes the
      socket: the loop spins at 100% CPU and never reconnects. If `readline()`
      raises, the loop goes on with a stale or unset `line`. Reconnect with
      backoff.
- [ ] **Availability only follows the channel's `enable` register.** When the
      daemon is down or a node is unplugged, entities keep their last state.
      Mark them unavailable based on the gateway connection and on node
      liveness (VSCP node heartbeat, CLASS1.INFORMATION, is not used yet).
- [ ] **No state refresh after a node reset or a reconnect.** Registers are
      read once at discovery and then only updated from events; events missed
      during an outage leave the state wrong. Re-read channels on reconnect and
      when a node comes back.
- [ ] **Setup does not raise `ConfigEntryNotReady`.** If the daemon is not up
      when HA starts, setup fails for good instead of retrying.

## 2. Wall switch inputs as events

- [ ] Pushbuttons only show as a `binary_sensor` that flicks on and off. Expose
      inputs as event entities and/or device triggers (pressed / released /
      long press), like Hue, Shelly and Zigbee remotes do.

## 3. Decoupled (detached) mode

- [ ] Let a wall switch report to HA only, without driving its light (for smart
      bulbs or HA-only logic). Today this needs a manual bind to an unused
      zone/subzone.
- [ ] Add an **unbind** button to undo a binding.

## 4. Light behaviour

- [ ] **Power-on behaviour** config entity (off / on / restore previous state).
      Needs firmware support.
- [ ] **Flash does not match HA semantics.** HA's `flash` blinks and returns to
      the previous state; here it sets a lasting flashing state that HA shows
      as plain "on" (`LightChannel.is_on`). Expose slow/fast flash as an
      `effect` instead.
- [ ] **`brightness: 0` is not treated as off.** `async_turn_on` sends TURN_ON
      followed by CHANGE_LEVEL 0.
- [ ] **Transition** support, if the dimmer firmware can ramp.
- [ ] **Auto-off is split into two numbers** (hours and minutes). Consider a
      single duration, and/or a "turn on for X minutes" action.

## 5. Discovery and device lifecycle

- [ ] **Discovery runs only once, at startup.** Nodes added later, or nodes
      that come back with a new nickname, need a restart. Add a "Rescan"
      button, a periodic scan, or react to the "new node online" event.
- [ ] **No `async_remove_config_entry_device`**: a dead node cannot be deleted
      from the UI.

## 6. Integration plumbing

- [ ] Config flow: test the connection (the `errors` dict is never filled),
      abort on a duplicate daemon (unique ID), add a reconfigure step.
- [ ] Diagnostics download (`diagnostics.py`).
- [ ] Translations for `services.yaml`.
