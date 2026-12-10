"""Follow each solar charger by serial and keep the reviewed MQTT identities."""
import json
import os
from pathlib import Path
import tempfile
import unittest

import yaml

try:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.template import Template
except ImportError:
    if os.environ.get('REQUIRE_HA_RUNTIME') == '1':
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'config/packages/victron_solarcharger_serial.yaml'
LEARN_ID = 'victron_solarcharger_serial_learn'
DISCOVERY_ID = 'victron_solarcharger_serial_discovery'
HELPERS = {
    'ppv1': 'input_text.victron_ppv1_topic',
    'ppv2': 'input_text.victron_ppv2_topic',
    'ppv3': 'input_text.victron_ppv3_topic',
}
SERIALS = {
    'HQ241439UT6': 'ppv1',
    'HQ2440PNG2Z': 'ppv2',
    'HQ24377FT4D': 'ppv3',
}
DISCOVERY_TOPICS = [
    f'homeassistant/sensor/{slot}_{kind}/config'
    for slot in ('ppv1', 'ppv2', 'ppv3')
    for kind in ('w', 'c', 'kwh')
]
IDENTITIES = {
    'ppv1_w': ('ppv1_w', 'sensor.ppv1_w'),
    'ppv1_c': ('ppv1_c', 'sensor.ppv1_c'),
    'ppv1_kwh': ('ppv1_kwh', 'sensor.ppv1_kwh'),
    'ppv2_w': ('ppv2_w', 'sensor.ppv2_w'),
    'ppv2_c': ('ppv2_c', 'sensor.ppv2_c'),
    'ppv2_kwh': ('ppv2_kwh', 'sensor.ppv2_kwh'),
    # The installed power entity uses this historical unique ID.
    'ppv3_w': ('ppv3w', 'sensor.ppv3_w'),
    'ppv3_c': ('ppv3_c', 'sensor.ppv3_c'),
    'ppv3_kwh': ('ppv3_kwh', 'sensor.ppv3_kwh'),
}


def load_package():
    return yaml.safe_load(PACKAGE.read_text())


def load_rule(rule_id):
    return next(rule for rule in load_package()['automation'] if rule['id'] == rule_id)


def discovery_publishes(rule):
    return [step for action in rule['actions'] for step in action['then']
            if step.get('service') == 'mqtt.publish']


class StructureTest(unittest.TestCase):
    def test_static_mqtt_configuration_no_longer_defines_the_ppv_entities(self):
        mqtt = json.dumps(yaml.safe_load((ROOT / 'config/mqtt.yaml').read_text()))
        for pinned in ('ppv1_w', 'ppv2_c', 'ppv3kwh', 'ppv3_kwh', 'solarcharger/29'):
            self.assertNotIn(pinned, mqtt)

    def test_package_pins_no_portal_or_device_instance(self):
        text = PACKAGE.read_text()
        self.assertNotIn('b827ebea1ece', text)
        self.assertNotIn('/solarcharger/29', text)
        self.assertNotIn('000000000000', text)

    def test_three_helpers_hold_only_a_base_topic(self):
        helpers = load_package()['input_text']
        self.assertEqual(set(helpers), {name.split('.')[-1] for name in HELPERS.values()})
        for helper in helpers.values():
            self.assertEqual(helper['max'], 255)
            self.assertNotIn('initial', helper)

    def test_discovery_is_retained_read_only_and_complete(self):
        publishes = [step['data'] for step in discovery_publishes(load_rule(DISCOVERY_ID))]
        self.assertEqual([publish['topic'] for publish in publishes], DISCOVERY_TOPICS)
        self.assertTrue(all(publish['retain'] is True for publish in publishes))
        self.assertNotIn('/W/', json.dumps([publish['topic'] for publish in publishes]))

    def test_every_slot_has_its_own_action_instead_of_one_choose(self):
        # choose runs the first matching option only, so a choose here publishes
        # ppv1 alone. Each slot needs its own if action to publish all three.
        rule = load_rule(DISCOVERY_ID)
        self.assertNotIn('choose', json.dumps(rule['actions']))
        self.assertEqual(len(rule['actions']), 3)
        for action in rule['actions']:
            self.assertEqual(set(action), {'if', 'then'})
            self.assertEqual(len(discovery_publishes({'actions': [action]})), 3)

    def test_learning_writes_the_helper_of_the_matched_slot(self):
        rule = load_rule(LEARN_ID)
        self.assertEqual(rule['triggers'][0]['topic'], 'victron/N/+/solarcharger/+/Serial')
        action = rule['actions'][0]
        self.assertEqual(action['service'], 'input_text.set_value')
        self.assertEqual(action['target']['entity_id'],
                         'input_text.victron_{{ slot }}_topic')


@unittest.skipUnless(HA_AVAILABLE, 'Home Assistant runtime is not installed')
class TemplateTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.hass = HomeAssistant(self.temp.name)

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self.temp.cleanup()

    def render_variables(self, rule, trigger):
        values = {}
        for name, value in rule['variables'].items():
            values[name] = Template(value, self.hass).async_render(
                {'trigger': trigger, **values})
        return values

    def learn(self, topic, value_json):
        trigger = {'topic': topic, 'payload_json': value_json}
        values = self.render_variables(load_rule(LEARN_ID), trigger)
        condition = load_rule(LEARN_ID)['conditions'][0]['value_template']
        return values, Template(condition, self.hass).async_render(
            {'trigger': trigger, **values})

    def option_payloads(self, bases):
        for slot, helper in HELPERS.items():
            self.hass.states.async_set(helper, bases[slot])
        rule = load_rule(DISCOVERY_ID)
        values = self.render_variables(rule, {})
        rendered = []
        for action in rule['actions']:
            condition = action['if'][0]['value_template']
            if not Template(condition, self.hass).async_render(values):
                continue
            for step in action['then']:
                data = step['data']
                rendered.append((data['topic'],
                                 json.loads(Template(data['payload'], self.hass)
                                            .async_render(values, parse_result=False))))
        return rendered

    async def test_each_serial_selects_its_slot_and_learns_the_portal_topic(self):
        for serial, slot in SERIALS.items():
            with self.subTest(serial=serial):
                values, accepted = self.learn(
                    'victron/N/b827ebea1ece/solarcharger/310/Serial',
                    {'value': serial})
                self.assertTrue(accepted)
                self.assertEqual(values['slot'], slot)
                self.assertEqual(values['base'],
                                 'victron/N/b827ebea1ece/solarcharger/310')
                self.assertEqual(values['serial'], serial)

    async def test_unknown_serials_and_malformed_topics_change_nothing(self):
        cases = (
            ('victron/N/p/solarcharger/290/Serial', {'value': 'HQ0000000000'}),
            ('victron/N/p/solarcharger/290/Serial', {}),
            ('victron/N/p/system/0/Serial', {'value': 'HQ241439UT6'}),
            ('victron/N/p/solarcharger/abc/Serial', {'value': 'HQ241439UT6'}),
            ('N/p/solarcharger/290/Serial', {'value': 'HQ241439UT6'}),
        )
        for topic, payload in cases:
            with self.subTest(topic=topic, payload=payload):
                values, accepted = self.learn(topic, payload)
                self.assertFalse(accepted)

    async def test_discovery_keeps_every_reviewed_identity(self):
        received = dict(self.option_payloads({
            'ppv1': 'victron/N/b827ebea1ece/solarcharger/310',
            'ppv2': 'victron/N/b827ebea1ece/solarcharger/311',
            'ppv3': 'victron/N/b827ebea1ece/solarcharger/312',
        }))
        self.assertEqual(list(received), DISCOVERY_TOPICS)
        for object_id, (unique_id, entity_id) in IDENTITIES.items():
            payload = received[f'homeassistant/sensor/{object_id}/config']
            self.assertEqual((payload['unique_id'], payload['default_entity_id']),
                             (unique_id, entity_id))

    async def test_all_three_helpers_publish_nine_discoveries(self):
        bases = {
            'ppv1': 'victron/N/b827ebea1ece/solarcharger/290',
            'ppv2': 'victron/N/b827ebea1ece/solarcharger/291',
            'ppv3': 'victron/N/b827ebea1ece/solarcharger/292',
        }
        actions = load_rule(DISCOVERY_ID)['actions']
        self.assertEqual([sorted(action) for action in actions], [['if', 'then']] * 3)
        received = dict(self.option_payloads(bases))
        self.assertEqual(len(received), 9)
        self.assertEqual(list(received), DISCOVERY_TOPICS)
        for slot, base in bases.items():
            with self.subTest(slot=slot):
                self.assertEqual(
                    received[f'homeassistant/sensor/{slot}_w/config']['state_topic'],
                    f'{base}/Yield/Power')

    async def test_discovery_follows_the_learned_instance(self):
        received = dict(self.option_payloads({
            'ppv1': 'victron/N/p/solarcharger/305',
            'ppv2': 'victron/N/p/solarcharger/306',
            'ppv3': 'victron/N/p/solarcharger/307',
        }))
        self.assertEqual(received['homeassistant/sensor/ppv1_w/config']['state_topic'],
                         'victron/N/p/solarcharger/305/Yield/Power')
        self.assertEqual(received['homeassistant/sensor/ppv2_c/config']['state_topic'],
                         'victron/N/p/solarcharger/306/Dc/0/Current')
        self.assertEqual(received['homeassistant/sensor/ppv3_kwh/config']['state_topic'],
                         'victron/N/p/solarcharger/307/History/Daily/0/Yield')

    async def test_empty_helpers_publish_nothing(self):
        for value in ('unknown', 'unavailable', '', 'victron/R/p/solarcharger/290'):
            with self.subTest(value=value):
                self.assertEqual(self.option_payloads({
                    'ppv1': value, 'ppv2': value, 'ppv3': value}), [])

    async def test_payload_templates_keep_the_measurement_contract(self):
        received = dict(self.option_payloads({
            'ppv1': 'victron/N/p/solarcharger/310',
            'ppv2': 'victron/N/p/solarcharger/311',
            'ppv3': 'victron/N/p/solarcharger/312',
        }))
        cases = (
            ('ppv1_w', 12.3456, '12'),
            ('ppv1_c', 12.3456, '12.35'),
            ('ppv1_kwh', 12.34567, '12.3457'),
        )
        for object_id, value, expected in cases:
            with self.subTest(object_id=object_id):
                payload = received[f'homeassistant/sensor/{object_id}/config']
                rendered = Template(payload['value_template'], self.hass).async_render(
                    {'value_json': {'value': value}})
                self.assertEqual(str(rendered), expected)
        power = received['homeassistant/sensor/ppv2_w/config']
        self.assertEqual((power['device_class'], power['unit_of_measurement']),
                         ('power', 'W'))


if __name__ == '__main__':
    unittest.main()
