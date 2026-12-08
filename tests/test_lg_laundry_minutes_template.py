"""Render the real LG laundry "minutes left" templates with HA states, no device I/O.

The package turns the LG cloud string ("H:MM:SS", polled every 300 s) into an
integer minutes-left value that ticks down locally between polls. All logic lives
in config/custom_templates/lg_laundry.jinja; these tests pin the behaviour that
matters:

  * a 4-minute-old cloud value of 27 min reads as 23 while the machine runs,
  * it freezes (no ticking) when the machine is not running, including the "-"
    state the integration reports when idle,
  * an exact hour is not truncated (the integration's format_time() returns
    "0:00:00" for round hours - the macro parses the string itself),
  * the value clamps at 0 and stops being available when the cloud has nothing,
  * the ETA and the cloud_minutes / cloud_age_min / stale attributes agree,
  * stale is only ever true for a running machine with a silent cloud.

`now()` is passed into the macro explicitly, so elapsed time is controlled
without touching Home Assistant internals.
"""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import tempfile
import unittest

try:
    import yaml
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.template import Template, async_load_custom_templates
except ImportError:
    # CI runs this file inside the pinned Home Assistant image; a skip there
    # would silently drop the only coverage of the template logic.
    if os.environ.get("REQUIRE_HA_RUNTIME") == "1":
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True


CONFIG = Path(__file__).resolve().parents[1] / "config"
PACKAGE = CONFIG / "packages/lg_laundry_remaining_minutes.yaml"


@unittest.skipUnless(HA_AVAILABLE, "Home Assistant runtime is not installed")
class LgLaundryMinutesTemplateTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sensors = {
            sensor["unique_id"]: sensor
            for sensor in yaml.safe_load(PACKAGE.read_text())["template"][0]["sensor"]
        }
        self.offset_min = 0.0
        self._tmp = tempfile.TemporaryDirectory()
        os.symlink(CONFIG / "custom_templates", Path(self._tmp.name) / "custom_templates")
        self.hass = HomeAssistant(self._tmp.name)
        await async_load_custom_templates(self.hass)

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self._tmp.cleanup()

    def fake_now(self):
        return datetime.now(timezone.utc) + timedelta(minutes=self.offset_min)

    def render(self, unique_id, key, minutes):
        self.offset_min = minutes
        template = self.sensors[unique_id]
        if key != "state" and key != "availability":
            template = template["attributes"]
        source = template[key]
        return Template(source, self.hass).async_render({"now": self.fake_now})

    def set_laundry(self, run_state, remaining):
        self.hass.states.async_set("sensor.washer_run_state", run_state, {})
        self.hass.states.async_set("sensor.dryer_run_state", run_state, {})
        self.hass.states.async_set("sensor.washer_remaining_time", remaining, {})
        self.hass.states.async_set("sensor.dryer_remaining_time", remaining, {})

    async def test_ticks_while_running(self):
        self.set_laundry("Washing", "0:27:00")
        self.assertEqual(self.render("lg_washer_minutes_left", "state", 4), 23)

    async def test_freezes_when_not_running(self):
        for run_state in ("Standby", "End", "Paused", "-"):
            with self.subTest(run_state=run_state):
                self.set_laundry(run_state, "0:27:00")
                self.assertEqual(self.render("lg_washer_minutes_left", "state", 4), 27)

    async def test_exact_hour_is_not_truncated(self):
        self.set_laundry("Washing", "1:00:00")
        self.assertEqual(self.render("lg_washer_minutes_left", "state", 0.02), 60)

    async def test_clamps_at_zero_and_handles_missing_data(self):
        self.set_laundry("Washing", "0:05:00")
        self.assertEqual(self.render("lg_washer_minutes_left", "state", 10), 0)

        self.set_laundry("Washing", "unknown")
        self.assertIsNone(self.render("lg_washer_minutes_left", "state", 1))
        self.assertFalse(self.render("lg_washer_minutes_left", "availability", 1))

    async def test_attributes_and_eta(self):
        self.set_laundry("Washing", "0:27:00")
        self.assertEqual(self.render("lg_washer_minutes_left", "cloud_minutes", 4), 27)
        self.assertEqual(self.render("lg_washer_minutes_left", "cloud_age_min", 4), 4.0)
        self.assertFalse(self.render("lg_washer_minutes_left", "stale", 4))

        cloud_updated = self.hass.states.get("sensor.washer_remaining_time").last_updated
        eta = self.render("lg_washer_finish_at", "state", 4)
        self.assertEqual(datetime.fromisoformat(eta), cloud_updated + timedelta(minutes=27))

        self.hass.states.async_set("sensor.washer_run_state", "Standby", {})
        self.assertFalse(self.render("lg_washer_finish_at", "availability", 4))

    async def test_stale_is_only_reported_while_running(self):
        self.set_laundry("Standby", "0:27:00")
        self.assertFalse(self.render("lg_washer_minutes_left", "stale", 120))

        self.set_laundry("Washing", "0:27:00")
        self.assertFalse(self.render("lg_washer_minutes_left", "stale", 30))
        self.assertTrue(self.render("lg_washer_minutes_left", "stale", 120))

        self.hass.states.async_set("sensor.washer_run_state", "Standby", {})
        self.assertFalse(self.render("lg_washer_minutes_left", "stale", 120))

    async def test_dryer_uses_the_same_logic(self):
        self.set_laundry("Drying", "1:15:00")
        self.assertEqual(self.render("lg_dryer_minutes_left", "state", 2), 73)
        self.assertTrue(self.render("lg_dryer_finish_at", "state", 2).startswith("20"))


if __name__ == "__main__":
    unittest.main()
