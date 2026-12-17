"""Check curtain calibration and bogus-position filtering without devices."""
from datetime import timedelta
import os
from pathlib import Path
import tempfile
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


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant runtime is not installed")
class CurtainCalibrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="curtain-calibration-test-")
        self.hass = HomeAssistant(self.temp.name)
        source = ROOT / "config/packages/curtain_voice_controls.yaml"
        data = yaml.load(source.read_text(), Loader=SecretLoader)
        self.covers = {
            cover["default_entity_id"]: cover
            for cover in data["template"][0]["cover"]
        }
        self.assertEqual(set(self.covers), set(COVERS))
        self.automation = next(
            item for item in data["automation"]
            if item.get("id") == "curtain_voice_save_position"
        )

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self.temp.cleanup()

    def put(self, entity, state, attributes=None, seconds_ago=0):
        now = dt_util.utcnow()
        stamp = now - timedelta(seconds=seconds_ago)
        self.hass.states._states[entity] = State(
            entity, state, attributes or {}, last_changed=stamp, last_updated=stamp
        )

    def render(self, cover_id, stored=37):
        self.hass.states.async_set(
            cover_id.replace("cover.", "input_number.") + "_position", str(stored)
        )
        return int(Template(self.covers[cover_id]["position"], self.hass).async_render())

    def test_every_cover_maps_calibrated_endpoints_to_exact_0_and_100(self):
        for cover_id, (guard, motor, invert) in COVERS.items():
            cases = ((0, 0), (1, 0), (2, 2), (35, 35), (98, 98), (99, 100), (100, 100))
            for corrected, expected in cases:
                raw = (100 - corrected) if invert else corrected
                with self.subTest(cover=cover_id, corrected=corrected):
                    self.put(guard, "on", seconds_ago=120)
                    self.put(motor, "open", {"current_position": raw}, seconds_ago=60)
                    self.assertEqual(self.render(cover_id), expected)

    def test_full_open_and_close_render_exact_endpoints(self):
        for cover_id, (guard, motor, invert) in COVERS.items():
            for expected, raw in ((100, 1 if invert else 99), (0, 99 if invert else 1)):
                with self.subTest(cover=cover_id, expected=expected):
                    self.put(guard, "on", seconds_ago=120)
                    self.put(motor, "open", {"current_position": raw}, seconds_ago=60)
                    self.assertEqual(self.render(cover_id), expected)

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

    def test_trusted_genuine_50_is_projected(self):
        for cover_id, (guard, motor, invert) in COVERS.items():
            raw = 50  # inverted midpoint is also 50
            with self.subTest(cover=cover_id):
                self.put(guard, "on", seconds_ago=120)
                self.put(motor, "open", {"current_position": raw}, seconds_ago=60)
                self.assertEqual(self.render(cover_id, stored=37), 50)

    def test_save_position_automation_has_same_guards(self):
        condition = self.automation["conditions"][0]["value_template"]
        corrected = self.automation["actions"][0]["variables"]["corrected"]
        self.assertIn("is_state(guard, 'on')", condition)
        self.assertIn("states(entity) in ['open', 'closed']", condition)
        self.assertIn(">= 50", condition)
        self.assertIn(">= as_timestamp(states[guard].last_changed, 0)", condition)
        self.assertIn("c <= 1", corrected)
        self.assertIn("c >= 99", corrected)


if __name__ == "__main__":
    unittest.main()
