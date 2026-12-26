"""Check curtain calibration and bogus-position filtering without devices."""
import ast
from datetime import timedelta
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

try:
    import yaml
    from homeassistant.core import HomeAssistant, State
    from homeassistant.helpers.template import Template
    from homeassistant.util import dt as dt_util
except ImportError:
    if os.environ.get("REQUIRE_HA_RUNTIME") == "1":
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

ROOT = Path(os.environ.get("CURTAIN_TEST_ROOT", Path(__file__).resolve().parents[1]))


class SecretLoader(yaml.SafeLoader if HA_AVAILABLE else object):
    pass


if HA_AVAILABLE:
    SecretLoader.add_constructor(
        "!secret", lambda loader, node: loader.construct_scalar(node)
    )


# entity_id: (guard, motor, invert)
COVERS = {
    "cover.curtain_voice_living": ("switch.living_guard", "cover.living_curtains_l", True),
    "cover.curtain_voice_living_sheer": (
        "switch.living_guard",
        "cover.living_light_curtains_l",
        False,
    ),
    "cover.curtain_voice_dining": ("switch.dining_guard", "cover.dining_curtains_l", True),
    "cover.curtain_voice_kitchen": ("switch.kitchen_guard", "cover.kitchen_curtains_l", False),
    "cover.curtain_voice_bedroom": ("switch.bedroom_guard", "cover.bedroom_curtains_l", True),
    "cover.curtain_voice_studio": ("switch.studio_guard", "cover.studio_curtains", False),
    "cover.curtain_voice_mishka_one": (
        "switch.mishka_guard",
        "cover.mishka_curtains_one_l",
        False,
    ),
    "cover.curtain_voice_mishka_two": (
        "switch.mishka_guard",
        "cover.mishka_curtains_two_l",
        False,
    ),
}

# Calibrated endpoint limits per voice cover: (low, high).
ENDPOINTS = {
    "cover.curtain_voice_kitchen": (3, 97),
}

# Studio ZHA cover reverts to a stale position after its movement timeout, so
# its wrapper reads the saved position instead of the physical state directly.
PHYSICAL_TRUSTED = tuple(
    cover_id for cover_id in COVERS if cover_id != "cover.curtain_voice_studio"
)


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant runtime is not installed")
class CurtainCalibrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="curtain-calibration-test-")
        self.hass = HomeAssistant(self.temp.name)
        source = ROOT / "config/packages/curtain_voice_controls.yaml"
        data = yaml.load(source.read_text(), Loader=SecretLoader)
        covers = {
            cover["default_entity_id"]: cover
            for cover in data["template"][0]["cover"]
        }
        self.all_curtains = covers.pop("cover.curtain_voice_all")
        self.covers = covers
        self.assertEqual(set(self.covers), set(COVERS))
        self.assertEqual(self.all_curtains["device_class"], "curtain")
        for action in ("open_cover", "close_cover", "stop_cover", "set_cover_position"):
            self.assertEqual(
                set(self.all_curtains[action][0]["target"]["entity_id"]),
                set(COVERS),
            )
        self.automation = next(
            item for item in data["automation"]
            if item.get("id") == "curtain_voice_save_position"
        )

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self.temp.cleanup()

    def put(self, entity, state, attributes=None, seconds_ago=0, state_changed_ago=None):
        now = dt_util.utcnow()
        stamp = now - timedelta(seconds=seconds_ago)
        changed = now - timedelta(
            seconds=seconds_ago if state_changed_ago is None else state_changed_ago
        )
        self.hass.states._states[entity] = State(
            entity,
            state,
            attributes or {},
            last_changed=changed,
            last_updated=stamp,
        )

    def render(self, cover_id, stored=37):
        self.hass.states.async_set(
            cover_id.replace("cover.", "input_number.") + "_position", str(stored)
        )
        return int(Template(self.covers[cover_id]["position"], self.hass).async_render())

    def test_every_cover_maps_calibrated_endpoints_to_exact_0_and_100(self):
        for cover_id in PHYSICAL_TRUSTED:
            guard, motor, invert = COVERS[cover_id]
            low, high = ENDPOINTS.get(cover_id, (1, 99))
            cases = ((low, 0), (low + 1, low + 1), (45, 45), (high - 1, high - 1), (high, 100))
            for corrected, expected in cases:
                raw = (100 - corrected) if invert else corrected
                with self.subTest(cover=cover_id, corrected=corrected):
                    self.put(guard, "on", seconds_ago=120)
                    self.put(motor, "open", {"current_position": raw}, seconds_ago=60)
                    self.assertEqual(self.render(cover_id), expected)

    def test_full_open_and_close_render_exact_endpoints(self):
        for cover_id in PHYSICAL_TRUSTED:
            guard, motor, invert = COVERS[cover_id]
            low, high = ENDPOINTS.get(cover_id, (1, 99))
            for expected, corrected in ((100, high), (0, low)):
                raw = (100 - corrected) if invert else corrected
                with self.subTest(cover=cover_id, expected=expected):
                    self.put(guard, "on", seconds_ago=120)
                    self.put(motor, "open", {"current_position": raw}, seconds_ago=60)
                    self.assertEqual(self.render(cover_id), expected)

    def test_stuck_endpoint_state_is_projected_for_kitchen(self):
        cover_id = "cover.curtain_voice_kitchen"
        guard, motor, _invert = COVERS[cover_id]
        for state, raw, expected in (("opening", 97, 100), ("closing", 3, 0), ("closing", 2, 0)):
            with self.subTest(state=state, raw=raw):
                self.put(guard, "on", seconds_ago=120)
                self.put(motor, state, {"current_position": raw}, seconds_ago=5)
                self.assertEqual(self.render(cover_id), expected)
        for raw in (46, 50):
            with self.subTest(intermediate=raw):
                self.put(guard, "on", seconds_ago=120)
                self.put(motor, "opening", {"current_position": raw}, seconds_ago=5)
                self.assertEqual(self.render(cover_id, stored=37), 37)

    def test_mishka_trusts_moving_non_50_position(self):
        cover_id = "cover.curtain_voice_mishka_one"
        guard, motor, _invert = COVERS[cover_id]
        for raw, expected in ((100, 100), (0, 0), (76, 76)):
            with self.subTest(raw=raw):
                self.put(guard, "on", seconds_ago=120)
                self.put(motor, "opening", {"current_position": raw}, seconds_ago=5)
                self.assertEqual(self.render(cover_id, stored=37), expected)
        self.put(guard, "on", seconds_ago=120)
        self.put(motor, "opening", {"current_position": 50}, seconds_ago=5)
        self.assertEqual(self.render(cover_id, stored=37), 37)

    def test_other_covers_do_not_trust_moving_endpoint(self):
        cover_id = "cover.curtain_voice_living"
        guard, motor, _invert = COVERS[cover_id]
        self.put(guard, "on", seconds_ago=120)
        self.put(motor, "opening", {"current_position": 0}, seconds_ago=5)
        self.assertEqual(self.render(cover_id, stored=37), 37)

    def test_every_cover_stops_its_motor(self):
        for cover_id, (_guard, motor, _invert) in COVERS.items():
            with self.subTest(cover=cover_id):
                actions = self.covers[cover_id]["stop_cover"]
                rf = next(
                    step for step in actions
                    if step.get("action") == "esphome.rf_send_dooya_code"
                )
                self.assertEqual(rf["data"]["button"], 5)
                self.assertEqual(rf["data"]["check"], 5)
                self.assertEqual(rf["data"]["repeats"], 3)
                self.assertEqual(rf["continue_on_error"], True)
                action = actions[-1]
                self.assertEqual(action["action"], "cover.stop_cover")
                self.assertEqual(action["target"]["entity_id"], "{{ motor }}")
                self.assertEqual(action["continue_on_error"], True)

    def test_mishka_open_close_use_direction_command(self):
        for cover_id in ("cover.curtain_voice_mishka_one", "cover.curtain_voice_mishka_two"):
            cover = self.covers[cover_id]
            for action_name, service in (("open_cover", "cover.open_cover"), ("close_cover", "cover.close_cover")):
                with self.subTest(cover=cover_id, action=action_name):
                    last = next(
                        step for step in reversed(cover[action_name])
                        if step.get("action") == service
                    )
                    self.assertEqual(last["action"], service)
                    self.assertEqual(last["target"]["entity_id"], "{{ motor }}")

    def test_guard_off_filters_unavailable_and_bogus_50(self):
        for cover_id, (guard, motor, _invert) in COVERS.items():
            for motor_state, attributes in (("unavailable", {}), ("open", {"current_position": 50})):
                with self.subTest(cover=cover_id, motor_state=motor_state):
                    self.put(guard, "off", seconds_ago=120)
                    self.put(motor, motor_state, attributes, seconds_ago=1)
                    self.assertEqual(self.render(cover_id, stored=37), 37)

    def test_guard_on_filters_warmup_stale_and_bogus_motion_50(self):
        for cover_id, (guard, motor, _invert) in COVERS.items():
            with self.subTest(cover=cover_id, case="warmup"):
                self.put(guard, "on", seconds_ago=10)
                self.put(motor, "open", {"current_position": 50}, seconds_ago=5)
                self.assertEqual(self.render(cover_id, stored=37), 37)
            with self.subTest(cover=cover_id, case="stale"):
                self.put(guard, "on", seconds_ago=120)
                self.put(motor, "open", {"current_position": 50}, seconds_ago=180)
                self.assertEqual(self.render(cover_id, stored=37), 37)
            with self.subTest(cover=cover_id, case="moving"):
                self.put(guard, "on", seconds_ago=120)
                self.put(motor, "opening", {"current_position": 50}, seconds_ago=5)
                self.assertEqual(self.render(cover_id, stored=37), 37)

    def test_studio_ignores_stale_physical_timeout(self):
        cover_id = "cover.curtain_voice_studio"
        guard, motor, _invert = COVERS[cover_id]
        self.put(guard, "on", seconds_ago=600)
        self.put(motor, "closed", {"current_position": 0}, seconds_ago=5)
        self.assertEqual(self.render(cover_id, stored=100), 100)

    def test_trusted_genuine_50_and_reconnect_50(self):
        for cover_id in PHYSICAL_TRUSTED:
            guard, motor, _invert = COVERS[cover_id]
            with self.subTest(cover=cover_id, case="genuine"):
                self.put(guard, "on", seconds_ago=120)
                self.put(
                    motor,
                    "open",
                    {"current_position": 50},
                    seconds_ago=5,
                    state_changed_ago=60,
                )
                self.assertEqual(self.render(cover_id, stored=37), 50)
            with self.subTest(cover=cover_id, case="reconnect"):
                self.put(guard, "on", seconds_ago=120)
                self.put(motor, "open", {"current_position": 50}, seconds_ago=5)
                self.assertEqual(self.render(cover_id, stored=37), 37)

    def test_save_position_automation_renders_calibration_and_guards(self):
        condition_template = self.automation["conditions"][0]["value_template"]
        cfg_template = self.automation["actions"][0]["variables"]["cfg"]
        corrected_template = self.automation["actions"][1]["variables"]["corrected"]

        def evaluate(cover_id):
            guard, motor, _invert = COVERS[cover_id]
            trigger = SimpleNamespace(entity_id=motor)
            condition = bool(
                Template(condition_template, self.hass).async_render(
                    {"trigger": trigger}
                )
            )
            cfg = Template(cfg_template, self.hass).async_render({"trigger": trigger})
            if isinstance(cfg, str):
                cfg = ast.literal_eval(cfg)
            corrected = int(
                Template(corrected_template, self.hass).async_render(
                    {"trigger": trigger, "cfg": cfg}
                )
            )
            return guard, condition, corrected

        kitchen = "cover.curtain_voice_kitchen"
        for state, raw, expected in (("opening", 97, 100), ("closing", 3, 0), ("closing", 2, 0)):
            with self.subTest(cover=kitchen, state=state, raw=raw):
                guard, _motor, _invert = COVERS[kitchen]
                self.put(guard, "on", seconds_ago=120)
                self.put("cover.kitchen_curtains_l", state, {"current_position": raw}, seconds_ago=5)
                guard, condition, corrected = evaluate(kitchen)
                self.assertTrue(condition)
                self.assertEqual(corrected, expected)

        with self.subTest(cover=kitchen, case="intermediate"):
            self.put("switch.kitchen_guard", "on", seconds_ago=120)
            self.put("cover.kitchen_curtains_l", "opening", {"current_position": 46}, seconds_ago=5)
            _guard, condition, _corrected = evaluate(kitchen)
            self.assertFalse(condition)

        mishka = "cover.curtain_voice_mishka_one"
        for state, raw, expected in (("open", 100, 100), ("closed", 0, 0)):
            with self.subTest(cover=mishka, state=state, raw=raw):
                self.put("switch.mishka_guard", "on", seconds_ago=120)
                self.put("cover.mishka_curtains_one_l", state, {"current_position": raw}, seconds_ago=5)
                _guard, condition, corrected = evaluate(mishka)
                self.assertTrue(condition)
                self.assertEqual(corrected, expected)

        with self.subTest(cover=mishka, case="moving endpoint"):
            self.put("switch.mishka_guard", "on", seconds_ago=120)
            self.put("cover.mishka_curtains_one_l", "opening", {"current_position": 100}, seconds_ago=5)
            _guard, condition, corrected = evaluate(mishka)
            self.assertTrue(condition)
            self.assertEqual(corrected, 100)

        with self.subTest(cover=mishka, case="moving intermediate"):
            self.put("switch.mishka_guard", "on", seconds_ago=120)
            self.put("cover.mishka_curtains_one_l", "opening", {"current_position": 76}, seconds_ago=5)
            _guard, condition, corrected = evaluate(mishka)
            self.assertTrue(condition)
            self.assertEqual(corrected, 76)

        with self.subTest(cover=mishka, case="moving 50"):
            self.put("switch.mishka_guard", "on", seconds_ago=120)
            self.put("cover.mishka_curtains_one_l", "opening", {"current_position": 50}, seconds_ago=5)
            _guard, condition, _corrected = evaluate(mishka)
            self.assertFalse(condition)

        for cover_id, (guard, motor, _invert) in COVERS.items():
            with self.subTest(cover=cover_id, case="reconnect 50"):
                self.put(guard, "on", seconds_ago=120)
                self.put(motor, "open", {"current_position": 50}, seconds_ago=5)
                _guard, condition, _corrected = evaluate(cover_id)
                self.assertFalse(condition)
            with self.subTest(cover=cover_id, case="genuine 50"):
                self.put(guard, "on", seconds_ago=120)
                self.put(
                    motor,
                    "open",
                    {"current_position": 50},
                    seconds_ago=5,
                    state_changed_ago=60,
                )
                _guard, condition, corrected = evaluate(cover_id)
                self.assertTrue(condition)
                self.assertEqual(corrected, 50)


if __name__ == "__main__":
    unittest.main()
