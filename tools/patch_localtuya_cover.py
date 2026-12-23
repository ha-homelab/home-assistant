#!/usr/bin/env python3
"""Apply the bounded LocalTuya 2026.10.0 position hotfix to a copy.

Downloaded HACS source and device credentials are deliberately not vendored.
Pass an unmodified LocalTuya component directory and an output directory;
deploy only after testing the output files.

The hotfix does three things:
- keeps missing/invalid absolute cover positions unknown instead of raising;
- removes the synthetic 50 percent fallback for moving boolean/string positions;
- replaces stale device/entity status caches on reconnect instead of merging.
"""

import argparse
import hashlib
from pathlib import Path

COVER_MARKER = "# ha-homelab: tolerate missing absolute cover positions (v3)\n"
ENTITY_MARKER = "# ha-homelab: replace stale entity status on reconnect (v3)\n"
COORDINATOR_MARKER = "# ha-homelab: replace stale device status on reconnect (v3)\n"

COVER_REPLACEMENTS = (
    (
        "        self._current_cover_position = 0\n",
        "        self._current_cover_position = (\n"
        "            None if self._config[CONF_POSITIONING_MODE] == MODE_SET_POSITION\n"
        "            and self.has_config(CONF_CURRENT_POSITION_DP) else 0\n"
        "        )\n",
    ),
    ("        self._set_new_position = int | None\n", "        self._set_new_position = None\n"),
    (
        "        if state in (STATE_SET_CLOSING, STATE_SET_OPENING):\n",
        "        if state in (STATE_SET_CLOSING, STATE_SET_OPENING) and curr_pos is not None:\n",
    ),
    (
        "    def is_closed(self):\n        \"\"\"Return if the cover is closed or not.\"\"\"\n",
        "    def is_closed(self):\n        \"\"\"Return if the cover is closed or not.\"\"\"\n"
        "        if self.current_cover_position is None:\n            return None\n",
    ),
    (
        "        self._previous_state = self._state\n"
        "        self._state = self.dp_value(self._dp_id)\n",
        "        self._previous_state = self._state\n"
        "        self._state = self.dp_value(self._dp_id)\n"
        "        reconnecting = self._device.is_connecting\n",
    ),
    (
        "            if isinstance(curr_pos, (bool, str)):\n"
        "                closed = curr_pos in (True, \"fully_close\")\n"
        "                stopped = (\n"
        "                    self._previous_state is None or self._previous_state == self._state\n"
        "                )\n"
        "                curr_pos = 0 if stopped and closed else (100 if stopped else 50)\n\n"
        "            if self._position_inverted:\n"
        "                curr_pos = 100 - curr_pos\n\n"
        "            self._current_cover_position = curr_pos\n",
        "            if isinstance(curr_pos, (bool, str)):\n"
        "                closed = curr_pos in (True, \"fully_close\")\n"
        "                stopped = (\n"
        "                    self._previous_state is None or self._previous_state == self._state\n"
        "                )\n"
        "                # A moving boolean/string report is not a midpoint. Keep the\n"
        "                # previous observation instead of inventing a false 50%.\n"
        "                curr_pos = (0 if closed else 100) if stopped else None\n\n"
        "            # Command-only packets are valid. Keep the last observed position;\n"
        "            # an absent first observation must remain unknown, never 0% or 50%.\n"
        "            if isinstance(curr_pos, (int, float)) and 0 <= curr_pos <= 100:\n"
        "                if self._position_inverted:\n"
        "                    curr_pos = 100 - curr_pos\n"
        "                self._current_cover_position = curr_pos\n"
        "            elif reconnecting:\n"
        "                # A reconnect packet without a valid measured position must\n"
        "                # not keep the previous session's cached position or motion.\n"
        "                self._current_cover_position = None\n"
        "                self._current_state_action = STATE_STOPPED\n"
        "                self._set_new_position = None\n",
    ),
    (
        "            pos_diff = position - curr_pos\n",
        "            if curr_pos is None:\n"
        "                # Absolute targets work without a known starting position.\n"
        "                # Do not invent either progress or movement direction.\n"
        "                self._current_state_action = STATE_STOPPED\n"
        "                self.schedule_update_ha_state()\n                return\n"
        "            pos_diff = position - curr_pos\n",
    ),
    (
        "COVER_TIMEOUT_TOLERANCE = 3.0\n",
        "COVER_TIMEOUT_TOLERANCE = 3.0\nSTUCK_STATE_TIMEOUT = 60.0\n",
    ),
    (
        "        self._current_task = None\n\n    @property\n",
        "        self._current_task = None\n"
        "        self._state_reset_task = None\n\n    @property\n",
    ),
    (
        "            elif reconnecting:\n"
        "                # A reconnect packet without a valid measured position must\n"
        "                # not keep the previous session's cached position or motion.\n"
        "                self._current_cover_position = None\n"
        "                self._current_state_action = STATE_STOPPED\n"
        "                self._set_new_position = None\n\n"
        "        if (\n",
        "            elif reconnecting:\n"
        "                # A reconnect packet without a valid measured position must\n"
        "                # not keep the previous session's cached position or motion.\n"
        "                self._current_cover_position = None\n"
        "                self._current_state_action = STATE_STOPPED\n"
        "                self._set_new_position = None\n\n"
        "        if self._state == self._stop_cmd:\n"
        "            # A stop report means the motor is not moving, even when a\n"
        "            # missing position never reached the requested target.\n"
        "            self._current_state_action = STATE_STOPPED\n"
        "            self._set_new_position = None\n"
        "            if self._state_reset_task is not None:\n"
        "                self._state_reset_task.cancel()\n"
        "                self._state_reset_task = None\n\n"
        "        if (\n",
    ),
    (
        "        # Write state data.\n        self.schedule_update_ha_state()\n",
        "        self._schedule_state_reset()\n"
        "        # Write state data.\n        self.schedule_update_ha_state()\n\n"
        "    def _schedule_state_reset(self):\n"
        "        \"\"\"Clear a moving state that never received a position update.\"\"\"\n"
        "        if self._state_reset_task is not None:\n"
        "            self._state_reset_task.cancel()\n"
        "            self._state_reset_task = None\n"
        "        hass = getattr(self, \"hass\", None)\n"
        "        action = self._current_state_action\n"
        "        if hass is None or action == STATE_STOPPED:\n"
        "            return\n\n"
        "        async def reset():\n"
        "            try:\n"
        "                await asyncio.sleep(STUCK_STATE_TIMEOUT)\n"
        "                if self._current_state_action == action:\n"
        "                    self._current_state_action = STATE_STOPPED\n"
        "                    self._set_new_position = None\n"
        "                    self.schedule_update_ha_state()\n"
        "            except asyncio.CancelledError:\n"
        "                pass\n\n"
        "        self._state_reset_task = hass.async_create_task(reset())\n",
    ),
)

ENTITY_REPLACEMENTS = (
    (
        "            last_status = self._status.copy()\n\n"
        "            self._status = {} if status is None else {**self._status, **status}\n",
        "            last_status = self._status.copy()\n\n"
        "            # A connection/reconnect packet replaces the old status cache.\n"
        "            # Merging it keeps stale position DPs when the new packet omits them.\n"
        "            if status is None or self._device.is_connecting:\n"
        "                self._status = {} if status is None else dict(status)\n"
        "            else:\n"
        "                self._status = {**self._status, **status}\n",
    ),
    (
        "            if status != last_status:\n"
        "                if status:\n"
        "                    self.status_updated()\n\n"
        "                self.schedule_update_ha_state()\n",
        "            if status != last_status or self._device.is_connecting:\n"
        "                if status is not None and (status or self._device.is_connecting):\n"
        "                    self.status_updated()\n\n"
        "                self.schedule_update_ha_state()\n",
    ),
)

COORDINATOR_REPLACEMENTS = (
    (
        "                self.debug(\"Retrieving initial state\")\n"
        "                status = await self._interface.status(cid=self._node_id)\n"
        "                if status is None:\n"
        "                    raise Exception(\"Failed to retrieve status\")\n\n"
        "                self.status_updated(status)\n",
        "                self.debug(\"Retrieving initial state\")\n"
        "                status = await self._interface.status(cid=self._node_id)\n"
        "                if status is None:\n"
        "                    raise Exception(\"Failed to retrieve status\")\n\n"
        "                # Replace the old cache before dispatching connection status.\n"
        "                # Merging would carry a stale cover position into reconnect.\n"
        "                self._status = {}\n"
        "                self.status_updated(status)\n",
    ),
)


def _apply(source: str, marker: str, replacements: tuple, filename: str) -> str:
    if source.startswith(marker):
        return source
    if source.startswith("# ha-homelab:"):
        raise ValueError(
            "Old LocalTuya hotfix marker detected; restore the unmodified 2026.10.0 file"
        )
    result = source
    for before, after in replacements:
        if result.count(before) != 1:
            raise ValueError(
                f"Unexpected LocalTuya source in {filename}; inspect the new version before applying"
            )
        result = result.replace(before, after, 1)
    result = marker + result
    compile(result, f"localtuya/{filename}", "exec")
    return result


def patch_cover(source: str) -> str:
    return _apply(source, COVER_MARKER, COVER_REPLACEMENTS, "cover.py")


def patch_entity(source: str) -> str:
    return _apply(source, ENTITY_MARKER, ENTITY_REPLACEMENTS, "entity.py")


def patch_coordinator(source: str) -> str:
    return _apply(source, COORDINATOR_MARKER, COORDINATOR_REPLACEMENTS, "coordinator.py")


def patch(source: str) -> str:
    """Backward-compatible alias for patching cover.py."""
    return patch_cover(source)


PATCHERS = {
    "cover.py": patch_cover,
    "entity.py": patch_entity,
    "coordinator.py": patch_coordinator,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Unmodified LocalTuya component directory")
    parser.add_argument("output", type=Path, help="Separate output directory")
    args = parser.parse_args()
    if args.source.resolve() == args.output.resolve():
        parser.error("Use a separate output directory; retain the original for rollback")
    args.output.mkdir(parents=True, exist_ok=True)
    for name, patcher in PATCHERS.items():
        source_path = args.source / name
        source = source_path.read_text()
        result = patcher(source)
        (args.output / name).write_text(result)
        print(f"{name} input SHA256:", hashlib.sha256(source.encode()).hexdigest())
        print(f"{name} output SHA256:", hashlib.sha256(result.encode()).hexdigest())


if __name__ == "__main__":
    main()
