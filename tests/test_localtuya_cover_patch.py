"""Regression tests against actual installed HACS source, without HA/devices.

LOCAL_TUYA_COVER_SOURCE must point to the unmodified cover.py from the installed
LocalTuya version. entity.py and coordinator.py are read from the same directory
unless LOCAL_TUYA_ENTITY_SOURCE / LOCAL_TUYA_COORDINATOR_SOURCE override them.
LOCAL_TUYA_COVER_CANDIDATE optionally selects a reviewed cover.py port.
The AST extracts the real classes/functions; only HA transport/entity
dependencies are stubbed.
"""

import ast
import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
import unittest

from tools.patch_localtuya_cover import (
    patch_coordinator,
    patch_cover,
    patch_entity,
)


class EntityStub:
    def __init__(self, device, config, *args, **kwargs):
        self._device = device
        self._config = config
        self._dp_id = "1"
        self._status = {}
        self.writes = 0

    def has_config(self, key):
        return key in self._config

    def dp_value(self, key):
        return self._status.get(self._config.get(key, key))

    def debug(self, *args):
        pass

    def schedule_update_ha_state(self):
        self.writes += 1


class UpdateHandlerStub:
    def __init__(self):
        self._status = {"102": 50, "101": "open"}
        self._loaded = True
        self._device = SimpleNamespace(is_connecting=True)
        self.updated = 0
        self.scheduled = 0

    def connection_made(self):
        pass

    def status_updated(self):
        self.updated += 1

    def schedule_update_ha_state(self):
        self.scheduled += 1


def extract_update_handler(source: str):
    tree = ast.parse(source)
    handler = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_update_handler"
    )
    namespace = {}
    module = ast.Module(body=[handler], type_ignores=[])
    exec(compile(module, "localtuya/entity.py", "exec"), namespace)
    return namespace["_update_handler"]


@unittest.skipUnless(os.getenv("LOCAL_TUYA_COVER_SOURCE"), "Requires actual LocalTuya source")
class LocalTuyaCoverPatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cover_path = Path(os.environ["LOCAL_TUYA_COVER_SOURCE"])
        cls.source = cls.cover_path.read_text()
        cls.entity_source = Path(
            os.environ.get("LOCAL_TUYA_ENTITY_SOURCE", cls.cover_path.with_name("entity.py"))
        ).read_text()
        cls.coordinator_source = Path(
            os.environ.get(
                "LOCAL_TUYA_COORDINATOR_SOURCE",
                cls.cover_path.with_name("coordinator.py"),
            )
        ).read_text()
        cls.candidate = os.getenv("LOCAL_TUYA_COVER_CANDIDATE")
        source = Path(cls.candidate).read_text() if cls.candidate else patch_cover(cls.source)
        tree = ast.parse(source)
        cover = next(
            n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "LocalTuyaCover"
        )
        constants = {n.id for n in ast.walk(cover) if isinstance(n, ast.Name) and n.id.isupper()}
        ns = {key: key for key in constants}
        ns.update(
            LocalTuyaEntity=EntityStub,
            CoverEntity=type("CoverEntity", (), {}),
            asyncio=asyncio,
            time=__import__("time"),
            DEF_CMD_SET="open_close_stop",
        )
        exec(compile(ast.Module(body=[cover], type_ignores=[]), "localtuya/cover.py", "exec"), ns)
        cls.cover_class = ns["LocalTuyaCover"]
        cls.entity_handler = extract_update_handler(patch_entity(cls.entity_source))
        cls.coordinator_patched = patch_coordinator(cls.coordinator_source)

    def setUp(self):
        self.sent = []

        async def set_dp(value, dp):
            self.sent.append((dp, value))

        self.cover = self.cover_class(
            SimpleNamespace(is_connecting=False, set_dp=set_dp),
            {"CONF_POSITIONING_MODE": "MODE_SET_POSITION", "CONF_CURRENT_POSITION_DP": "3",
             "CONF_SET_POSITION_DP": "2", "CONF_POSITION_INVERTED": True}, "1")

    def update(self, status):
        self.cover._status = status
        self.cover.status_updated()

    def test_first_packet_without_position_remains_unknown(self):
        self.update({"1": "open"})
        self.assertIsNone(self.cover.current_cover_position)
        self.assertIsNone(self.cover.is_closed)
        self.assertFalse(self.cover.is_opening)
        self.assertEqual(self.cover._last_state, "open")

    def test_partial_packet_retains_observed_position(self):
        self.update({"1": "stop", "3": 30})
        self.assertEqual(self.cover.current_cover_position, 70)
        self.update({"1": "open"})
        self.assertEqual(self.cover.current_cover_position, 70)

    def test_invalid_numeric_position_does_not_replace_observation(self):
        self.update({"1": "stop", "3": 30})
        for value in (-1, 101, float("nan"), float("inf"), None):
            self.update({"1": "stop", "3": value})
            self.assertEqual(self.cover.current_cover_position, 70)

    def test_reconnect_packet_without_position_clears_stale_cache(self):
        self.update({"1": "stop", "3": 30})
        self.assertEqual(self.cover.current_cover_position, 70)
        self.cover._device.is_connecting = True
        self.update({"1": "stop"})
        self.assertIsNone(self.cover.current_cover_position)
        self.assertIsNone(self.cover.is_closed)

    def test_reconnect_numeric_position_replaces_stale_cache(self):
        self.update({"1": "stop", "3": 30})
        self.cover._device.is_connecting = True
        self.update({"1": "stop", "3": 10})
        self.assertEqual(self.cover.current_cover_position, 90)

    def test_reconnect_without_position_clears_stale_motion(self):
        self.update({"1": "open", "3": 30})
        self.cover._current_state_action = "STATE_OPENING"
        self.cover._set_new_position = 80
        self.assertTrue(self.cover.is_opening)
        self.cover._device.is_connecting = True
        self.update({"1": "open"})
        self.assertIsNone(self.cover.current_cover_position)
        self.assertFalse(self.cover.is_opening)
        self.assertIsNone(self.cover._set_new_position)
        self.assertEqual(self.cover._current_state_action, "STATE_STOPPED")

    def test_reconnect_moving_boolean_or_string_clears_stale_cache(self):
        self.update({"1": "open", "3": 30})
        self.assertEqual(self.cover.current_cover_position, 70)
        self.cover._device.is_connecting = True
        self.update({"1": "close", "3": "fully_open"})
        self.assertIsNone(self.cover.current_cover_position)
        self.assertNotEqual(self.cover.current_cover_position, 50)

    def test_timed_cover_reconnect_keeps_same_state_position(self):
        cover = self.cover_class(
            SimpleNamespace(is_connecting=True, set_dp=None),
            {"CONF_POSITIONING_MODE": "MODE_TIME_BASED", "CONF_SPAN_TIME": 10},
            "1",
        )
        cover._current_cover_position = 20
        cover._state = "open"
        cover._previous_state = "open"
        cover._timer_start = __import__("time").time() - 100
        cover._status = {"1": "open"}
        cover.status_updated()
        self.assertEqual(cover.current_cover_position, 20)

    def test_moving_boolean_or_string_position_does_not_invent_50(self):
        self.update({"1": "open", "3": 30})
        self.assertEqual(self.cover.current_cover_position, 70)
        self.update({"1": "stop", "3": "fully_close"})
        self.assertEqual(self.cover.current_cover_position, 70)
        self.assertNotEqual(self.cover.current_cover_position, 50)
        self.update({"1": "open", "3": False})
        self.assertEqual(self.cover.current_cover_position, 70)

    def test_stopped_boolean_or_string_endpoint_is_kept(self):
        self.cover._position_inverted = False
        self.update({"1": "stop", "3": "fully_close"})
        self.assertEqual(self.cover.current_cover_position, 0)
        self.update({"1": "stop", "3": True})
        self.assertEqual(self.cover.current_cover_position, 0)

    def test_absolute_target_with_unknown_position_does_not_invent_progress(self):
        self.update({"1": "open"})
        asyncio.run(self.cover.async_set_cover_position(ATTR_POSITION=35))
        self.assertEqual(self.sent, [("2", 65)])
        self.assertIsNone(self.cover.current_cover_position)
        self.assertFalse(self.cover.is_opening)
        self.assertFalse(self.cover.is_closing)
        self.assertEqual(self.cover.writes, 1)

    def test_endpoints_and_non_inverted_device(self):
        self.update({"1": "stop", "3": 100})
        self.assertEqual(self.cover.current_cover_position, 0)
        self.assertTrue(self.cover.is_closed)
        self.cover._position_inverted = False
        self.update({"1": "stop", "3": 100})
        self.assertEqual(self.cover.current_cover_position, 100)
        self.assertFalse(self.cover.is_closed)

    def test_entity_reconnect_replaces_stale_status_cache(self):
        stub = UpdateHandlerStub()
        handler = type(self).entity_handler
        handler.__globals__["self"] = stub
        handler({"101": "stop"})
        self.assertEqual(stub._status, {"101": "stop"})
        self.assertEqual(stub.updated, 1)
        self.assertEqual(stub.scheduled, 1)

        stub._device.is_connecting = False
        handler({"102": 2})
        self.assertEqual(stub._status, {"101": "stop", "102": 2})
        self.assertEqual(stub.updated, 2)
        stub._device.is_connecting = True
        handler({})
        self.assertEqual(stub._status, {})
        self.assertEqual(stub.updated, 3)
        self.assertEqual(stub.scheduled, 3)
        stub._device.is_connecting = False
        handler(None)
        self.assertEqual(stub._status, {})
        self.assertEqual(stub.updated, 3)
        self.assertEqual(stub.scheduled, 4)

    def test_coordinator_clears_cache_before_reconnect_status(self):
        tree = ast.parse(self.coordinator_patched)
        make_connection = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "_make_connection"
        )
        clear_lines = [
            node.lineno
            for node in ast.walk(make_connection)
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Attribute)
            and isinstance(node.targets[0].value, ast.Name)
            and node.targets[0].value.id == "self"
            and node.targets[0].attr == "_status"
            and isinstance(node.value, ast.Dict)
            and not node.value.keys
        ]
        status_lines = [
            node.lineno
            for node in ast.walk(make_connection)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "self"
            and node.func.attr == "status_updated"
            and node.args
            and isinstance(node.args[0], ast.Name)
            and node.args[0].id == "status"
        ]
        self.assertTrue(clear_lines)
        self.assertTrue(status_lines)
        self.assertLess(min(clear_lines), min(status_lines))

    def test_stop_report_clears_stuck_motion(self):
        self.update({"1": "open", "3": 30})
        self.cover._current_state_action = "STATE_SET_CLOSING"
        self.cover._set_new_position = 0
        self.assertTrue(self.cover.is_closing)
        self.update({"1": "stop", "3": 50})
        self.assertEqual(self.cover._current_state_action, "STATE_STOPPED")
        self.assertFalse(self.cover.is_closing)
        self.assertIsNone(self.cover._set_new_position)

    def test_patch_idempotent_and_rejects_unexpected_source(self):
        if self.candidate:
            self.skipTest("A future-version candidate is tested independently of the old generator")
        for source, patcher in (
            (self.source, patch_cover),
            (self.entity_source, patch_entity),
            (self.coordinator_source, patch_coordinator),
        ):
            patched = patcher(source)
            self.assertEqual(patcher(patched), patched)
            with self.assertRaises(ValueError):
                patcher("# Different upstream source\n")


if __name__ == "__main__":
    unittest.main()
