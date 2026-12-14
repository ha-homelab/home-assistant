"""Shared isolated Home Assistant harness for the notification package tests.

Each test gets its own HomeAssistant instance with no device I/O. The harness
copies the notification_service_available python_script into it, registers fake
delivery services and loads the shipped notify_optional sequence from
config/packages/runtime_resilience.yaml. The package under test, the shared
router, the HTML5 send_message schema and the router's own checks run
unchanged.

Deliveries are recorded at html5.send_message and at the two mobile_app
services, so a test can state exactly how many copies the router produced and
for whom. Routing through the real router is the point: a package that calls a
service directly, or that ignores the household mute, fails these tests.
"""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import tempfile
import unittest

try:
    from homeassistant import loader
    from homeassistant.bootstrap import async_load_base_functionality
    from homeassistant.components.html5.services import SERVICE_SEND_MESSAGE_SCHEMA
    from homeassistant.config_entries import ConfigEntries
    from homeassistant.core import HomeAssistant
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import config_validation as cv
    from homeassistant.helpers.script import Script
    from homeassistant.setup import async_setup_component
    import yaml
except ImportError:
    # CI runs these files inside the pinned Home Assistant image; a skip there
    # would silently drop the only coverage of the notification rules.
    if os.environ.get('REQUIRE_HA_RUNTIME') == '1':
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

MUTE = 'input_boolean.notifications_off'
VITALY = 'notify.mobile_app_als_iphone_89310'
MARIA = 'notify.mobile_app_marias_iphone'


@unittest.skipUnless(HA_AVAILABLE, 'Home Assistant runtime is not installed')
class NotificationHarnessCase(unittest.IsolatedAsyncioTestCase):
    """Boot isolated HA and record what the real notify_optional router sends."""

    # Subclasses may point the harness at a copied source bundle in an image.
    root_env = None
    temp_prefix = 'notification-harness-'
    # Set before loading a package to simulate a broken browser delivery.
    fail_browser = False

    @property
    def root(self):
        default = Path(__file__).resolve().parents[1]
        return Path(os.environ.get(self.root_env, default)) if self.root_env else default

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=self.temp_prefix)
        self.addCleanup(self.temp.cleanup)
        self.hass = HomeAssistant(self.temp.name)
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        loader.async_setup(self.hass)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.hass.config.skip_pip = True
        self.assertTrue(await async_load_base_functionality(self.hass))
        scripts = Path(self.temp.name) / 'python_scripts'
        scripts.mkdir()
        shutil.copyfile(self.root / 'config/python_scripts/notification_service_available.py',
                        scripts / 'notification_service_available.py')
        self.assertTrue(await async_setup_component(self.hass, 'python_script',
                                                    {'python_script': {}}))
        self.deliveries = []
        self.router_calls = []
        self.warnings = []
        self.hass.services.async_register('html5', 'send_message', self.record,
                                          schema=SERVICE_SEND_MESSAGE_SCHEMA)
        for service in (VITALY, MARIA):
            domain, name = service.split('.')
            self.hass.services.async_register(domain, name, self.record)
        self.hass.services.async_register('system_log', 'write', self.record)
        package = yaml.safe_load((self.root / 'config/packages/runtime_resilience.yaml').read_text())
        router = package['script']['notify_optional']
        self.router = Script(self.hass, cv.SCRIPT_SCHEMA(deepcopy(router['sequence'])),
                             'notify_optional', 'script',
                             script_mode=router.get('mode', 'single'),
                             max_runs=router.get('max', 10))
        # Observe the one caller boundary, then execute the actual shared router.
        self.hass.services.async_register('script', 'notify_optional', self.optional)
        self.hass.states.async_set(MUTE, 'off')

    async def optional(self, call):
        self.router_calls.append(deepcopy(dict(call.data)))
        await self.router.async_run(dict(call.data), context=call.context)

    async def record(self, call):
        service = f'{call.domain}.{call.service}'
        data = deepcopy(dict(call.data))
        if service == 'system_log.write':
            self.warnings.append(data)
            return
        self.deliveries.append((service, data))
        if service == 'html5.send_message' and self.fail_browser:
            raise HomeAssistantError('Simulated browser delivery failure')

    def load_package(self, package_path):
        return yaml.safe_load(Path(package_path).read_text())

    def make_automations_reloadable(self, package):
        """Let automation.reload find the package rules in configuration.yaml."""
        if not isinstance(package, dict):
            package = self.load_package(package)
        config_dir = Path(self.hass.config.config_dir)
        rules = config_dir / 'automations'
        rules.mkdir(exist_ok=True)
        (rules / 'rules.yaml').write_text(yaml.safe_dump(package['automation']))
        (config_dir / 'configuration.yaml').write_text(
            'automation: !include_dir_merge_list automations\n')

    async def async_start_package(self, package, expected_ids):
        """Load one package and return the entity ids it registered."""
        if not isinstance(package, dict):
            package = self.load_package(package)
        self.assertEqual([rule['id'] for rule in package['automation']],
                         list(expected_ids))
        self.assertTrue(await async_setup_component(self.hass, 'automation', package))
        await self.hass.async_start()
        await self.hass.async_block_till_done()
        automations = {state.attributes['id']: state.entity_id
                       for state in self.hass.states.async_all('automation')}
        self.assertEqual(set(automations), set(expected_ids))
        for entity in automations.values():
            self.assertEqual(self.hass.states.get(entity).state, 'on')
        return automations

    async def state(self, entity, value, attributes=None):
        if value is None:
            self.hass.states.async_remove(entity)
        else:
            self.hass.states.async_set(entity, value, attributes)
        await self.hass.async_block_till_done()

    def assert_one_delivery_pair(self, category, title, message):
        """One Chrome copy plus the router's single Vitaly phone copy."""
        self.assertEqual(self.router_calls, [{
            'notify_service': 'html5.send_message', 'notification_category': category,
            'notify_data': {'entity_id': 'notify.chrome', 'title': title,
                            'message': message, 'data': {'url': '/'}}}])
        self.assertEqual(self.deliveries, [
            ('html5.send_message', {'entity_id': ['notify.chrome'], 'title': title,
                                    'message': message, 'data': {'url': '/'}}),
            (VITALY, {'title': title, 'message': message, 'data': {'url': '/'}}),
        ])
        self.assertFalse(any(service == MARIA for service, _ in self.deliveries))
