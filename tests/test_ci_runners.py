"""Keep public CI off private runners and preserve legacy runner isolation."""
import json
from pathlib import Path
import re
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]

# Exact reviewed expressions prevent changing trust conditions or pool roles.
CI_RUNNER = (
    "${{ fromJSON((vars.CI_RUNNER_MODE == 'self-hosted' || vars.CI_RUNNER_MODE == "
    "'k3s') && ((github.event_name == 'pull_request' && "
    'github.event.pull_request.head.repo.full_name == github.repository) || '
    '(contains(fromJSON(\'["push","schedule","workflow_dispatch"]\'), github.event_name) '
    "&& github.ref == format('refs/heads/{0}', "
    "github.event.repository.default_branch))) && (vars.CI_RUNNER_LABELS || '[]') || "
    '\'["ubuntu-latest"]\') }}'
)
AUTOMATION_RUNNER = (
    "${{ fromJSON((vars.CI_RUNNER_MODE == 'self-hosted' || vars.CI_RUNNER_MODE == "
    "'k3s') && (github.event_name == 'workflow_run' && github.ref == "
    "format('refs/heads/{0}', github.event.repository.default_branch) && "
    "github.event.workflow_run.name == 'Quality gate' && "
    "github.event.workflow_run.event == 'pull_request' && "
    "github.event.workflow_run.status == 'completed' && "
    "github.event.workflow_run.conclusion == 'success' && "
    'github.event.workflow_run.head_repository.full_name == github.repository) && '
    '(vars.CI_RUNNER_AUTOMATION_LABELS || \'[]\') || \'["ubuntu-24.04"]\') }}'
)

APPROVAL_CONDITION = "github.event.workflow_run.conclusion == 'success' && github.event.workflow_run.event == 'pull_request' && github.ref == format('refs/heads/{0}', github.event.repository.default_branch) && github.event.workflow_run.name == 'Quality gate' && github.event.workflow_run.status == 'completed' && github.event.workflow_run.head_repository.full_name == github.repository"

# The bundle revision is the lock's fact, so a re-vendor does not rewrite the
# stems these tests pin; only the commit that rendered the bundles moves.
BUNDLE_REVISION = re.search(
    r'toolkit-.+-([0-9a-f]{40})\.yml$',
    next(iter(json.loads((ROOT / '.github/ci-toolkit-workflows.lock.json').read_text())['files'])),
).group(1)
DEPENDENCY_APPROVAL = f'toolkit-auto-approve-reusable-{BUNDLE_REVISION}.yml'
DEPENDENCY_MERGE = f'toolkit-auto-merge-{BUNDLE_REVISION}.yml'
DEPENDENCY_WORKFLOWS = {
    'auto-approve-dependencies.yml', 'auto-merge.yml',
    DEPENDENCY_APPROVAL, DEPENDENCY_MERGE,
}
# Vendored toolkit workflow: the renderer owns its runner and job shape, so the
# source/release boundary assertions stay with the workflows this repository writes.
VENDORED_WORKFLOWS = {'toolkit-drift.yml'}
# Rendered by the toolkit's install_release.py, so their runner ladder is the
# engine's, not this repository's; the other workflows keep their own copies.
GENERATED_WORKFLOWS = {'quality-gate.yml', 'release-pipeline.yml'}


class RunnerBoundaryTests(unittest.TestCase):
    def assert_workflow_token_boundary(self, filename, text):
        if filename != 'auto-approve.yml':
            self.assertNotIn('secrets.', text)
            return
        allowed = '${{ secrets.BOT_PAT }}'
        self.assertEqual(text.count(allowed), 1)
        self.assertNotIn('secrets.', text.replace(allowed, ''))
        workflow = yaml.safe_load(text)
        self.assertEqual(set(workflow['jobs']), {'approve'})
        job = workflow['jobs']['approve']
        self.assertEqual(job['if'], APPROVAL_CONDITION)
        scripts = [step for step in job['steps'] if 'run' in step]
        self.assertEqual(len(scripts), 1)
        self.assertEqual(scripts[0]['shell'], 'python3 -I {0}')
        self.assertEqual(scripts[0]['env']['GH_TOKEN'], allowed)
        self.assertNotIn('${{', scripts[0]['run'])
        self.assertNotIn('actions/checkout', text)
        self.assertNotIn('download-artifact', text)

    def test_human_review_secret_refuses_other_slots_secrets_and_untrusted_events(self):
        source = (ROOT / '.github/workflows/auto-approve.yml').read_text()
        self.assert_workflow_token_boundary('auto-approve.yml', source)
        allowed = '${{ secrets.BOT_PAT }}'
        mutations = {
            'other-secret': source.replace(allowed, '${{ secrets.OTHER_PAT }}'),
            'duplicate-secret': source + '\n# ' + allowed,
            'wrong-slot': source.replace('GH_TOKEN: ' + allowed, 'OTHER_TOKEN: ' + allowed),
            'wrong-script': source.replace('shell: python3 -I {0}', 'shell: bash'),
            'checkout': source + '\n# actions/checkout',
            'artifact': source + '\n# download-artifact',
        }
        for guard in (
            "github.event.workflow_run.conclusion == 'success'",
            "github.event.workflow_run.event == 'pull_request'",
            "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)",
            "github.event.workflow_run.name == 'Quality gate'",
            "github.event.workflow_run.status == 'completed'",
            "github.event.workflow_run.head_repository.full_name == github.repository",
        ):
            mutations['guard-' + guard] = source.replace('if: ' + APPROVAL_CONDITION,
                'if: ' + APPROVAL_CONDITION.replace(guard, 'true'), 1)
        for name, changed in mutations.items():
            with self.subTest(case=name), self.assertRaises((AssertionError, KeyError)):
                self.assert_workflow_token_boundary('auto-approve.yml', changed)
        with self.assertRaises(AssertionError):
            self.assert_workflow_token_boundary('ci.yml', source)

    def test_public_jobs_preserve_scoped_runner_and_token_boundaries(self):
        permissions = {
            'ci.yml': {'contents': 'read'},
            'codeql.yml': {'contents': 'read'},
            'quality-gate.yml': {'contents': 'read', 'actions': 'write'},
            'release-pipeline.yml': {'contents': 'read'},
            'release-build.yml': {'contents': 'read', 'actions': 'read'},
            'auto-approve.yml': {'contents': 'read', 'actions': 'read', 'pull-requests': 'write'},
            'toolkit-drift.yml': {'contents': 'read'},
        }
        permissions.update({name: {'contents': 'read'} for name in DEPENDENCY_WORKFLOWS})
        permissions.update({name: {'contents': 'read'} for name in VENDORED_WORKFLOWS})
        paths = list((ROOT / '.github/workflows').glob('*.yml'))
        self.assertEqual({path.name for path in paths}, set(permissions))
        calls = {
            ('quality-gate.yml', 'check-0'): './.github/workflows/ci.yml',
            ('quality-gate.yml', 'check-1'): './.github/workflows/codeql.yml',
            ('quality-gate.yml', 'check-2'): './.github/workflows/toolkit-drift.yml',
            ('release-pipeline.yml', 'checks'): './.github/workflows/quality-gate.yml',
            ('release-pipeline.yml', 'build'): './.github/workflows/release-build.yml',
        }
        job_permissions = {
            ('quality-gate.yml', 'check-0'): {'contents': 'read', 'actions': 'write'},
            ('quality-gate.yml', 'check-1'): {'contents': 'read', 'actions': 'write', 'security-events': 'write'},
            ('quality-gate.yml', 'check-2'): {'contents': 'read', 'actions': 'write'},
            ('codeql.yml', 'analyze'): {'contents': 'read', 'actions': 'read', 'security-events': 'write'},
            ('release-pipeline.yml', 'checks'): {'contents': 'read', 'actions': 'write', 'security-events': 'write'},
            ('release-pipeline.yml', 'build'): {'contents': 'read', 'actions': 'read'},
            ('release-pipeline.yml', 'fuzz'): {'contents': 'read'},
            ('release-pipeline.yml', 'proven'): {'contents': 'read', 'actions': 'read'},
            ('release-pipeline.yml', 'gate'): {'contents': 'read', 'actions': 'read'},
        }
        for job in ('prepare', 'candidate', 'stable', 'final'):
            job_permissions[('release-pipeline.yml', job)] = {'contents': 'write', 'actions': 'read'}
        for path in paths:
            workflow = yaml.safe_load(path.read_text())
            self.assertEqual(workflow['permissions'], permissions[path.name])
            if path.name in DEPENDENCY_WORKFLOWS or path.name in VENDORED_WORKFLOWS:
                # These exact metadata workflows have separate token/runner
                # assertions below; the six source/release workflows keep theirs.
                continue
            self.assert_workflow_token_boundary(path.name, path.read_text())
            for name, job in workflow['jobs'].items():
                with self.subTest(workflow=path.name, job=name):
                    self.assertEqual(job.get('permissions'), job_permissions.get((path.name, name)))
                    self.assertNotIn('secrets', job)
                    if 'uses' in job:
                        self.assertNotIn('runs-on', job)
                        if name == 'fuzz':
                            policy = json.loads((ROOT / '.release-policy.json').read_text())
                            self.assertEqual(job['uses'], 'victron-venus/venus-os-ci-toolkit/.github/workflows/fuzz.yml@' + policy['fuzzing']['toolkit_ref'])
                            self.assertEqual(job['permissions'], {'contents': 'read'})
                        else:
                            self.assertEqual(job['uses'], calls[(path.name, name)])
                        continue
                    if path.name == 'codeql.yml':
                        self.assertEqual(job['runs-on'], CI_RUNNER)
                    elif path.name == 'auto-approve.yml':
                        self.assertEqual(job['runs-on'], AUTOMATION_RUNNER)
                    elif path.name == 'ci.yml':
                        self.assertEqual(job['runs-on'], 'ubuntu-24.04')
                    else:
                        runner = job['runs-on']
                        self.assertIn("github.ref == format('refs/heads/{0}', github.event.repository.default_branch)", runner)
                        if path.name in GENERATED_WORKFLOWS:
                            # The rendered ladder ends on the measured hosted
                            # label, keeps private labels off a public
                            # repository, and gates every self-hosted tier
                            # behind a trusted event.
                            # The hosted term reads the allowance instead of
                            # naming a label (toolkit #892, `runner_tiers.HOSTED_UNSPENT`):
                            # a private repository whose month is spent refuses
                            # rather than bills.
                            self.assertIn("vars.CI_RUNNER_HOSTED_BUDGET != 'exhausted'", runner)
                            self.assertIn("&& '[\"ubuntu-24.04\"]')", runner)
                            # A refused job is named; an empty label set is the
                            # shape that let a spent tier claim work it cannot run
                            # (toolkit #770). The refusal is a named label, not a
                            # guard on the pool variable this test used to read.
                            self.assertNotIn("'[]'", runner)
                            self.assertIn("(github.event.repository.private == true && !(", runner)
                            self.assertIn("'[\"untrusted-event-refused\"]'", runner)
                            self.assertIn("(vars.CI_RUNNER_HOSTED_LABELS != '' && vars.CI_RUNNER_HOSTED_LABELS)", runner)
                            control_lane = (
                                "vars.CI_RUNNER_CONTROL_LABELS != '' && "
                                "vars.CI_RUNNER_CONTROL_LABELS"
                            ) in runner
                            if path.name == 'quality-gate.yml' and control_lane:
                                # The metadata role asks the control lane first
                                # and is never pool-eligible: a gate that spends
                                # its life waiting must not hold a work slot.
                                self.assertNotIn(
                                    "&& (vars.CI_RUNNER_LABELS != '' && vars.CI_RUNNER_LABELS)",
                                    runner,
                                )
                                self.assertLess(
                                    runner.index("contains(fromJSON('[\"push\",\"schedule\",\"workflow_dispatch\"]')"),
                                    runner.index(
                                        "vars.CI_RUNNER_CONTROL_LABELS != '' && vars.CI_RUNNER_CONTROL_LABELS"
                                    ),
                                )
                            else:
                                self.assertLess(
                                    runner.index("contains(fromJSON('[\"push\",\"schedule\",\"workflow_dispatch\"]')"),
                                    runner.index("&& (vars.CI_RUNNER_LABELS != '' && vars.CI_RUNNER_LABELS)"),
                                )
                            roles = set(re.findall(r"vars\.CI_RUNNER_PIN_([A-Z]+)", runner))
                            self.assertEqual(len(roles), 1, runner)
                            role = roles.pop()
                            self.assertIn("(vars.CI_RUNNER_PIN_{0} != '' && vars.CI_RUNNER_PIN_{0})".format(role), runner)
                            self.assertIn("(vars.CI_RUNNER_{0}_LABELS != '' && vars.CI_RUNNER_{0}_LABELS)".format(role), runner)
                        else:
                            self.assertIn("|| '[\"ubuntu-latest\"]'", runner)
                            self.assertIn("vars.CI_RUNNER_MODE == 'self-hosted'", runner)
                        if path.name == 'quality-gate.yml':
                            self.assertIn('github.event.pull_request.head.repo.full_name == github.repository', runner)
                        else:
                            self.assertNotIn('pull_request', runner)
                    for step in job.get('steps', []):
                        if step.get('uses', '').startswith('actions/checkout@'):
                            self.assertFalse(step['with']['persist-credentials'])
                            self.assertNotIn('token', step['with'])
                            self.assertNotIn('submodules', step['with'])

    def test_triggers_separate_validation_publication_and_metadata_only_approval(self):
        expected = {
            'ci.yml': {'workflow_call'},
            'codeql.yml': {'workflow_call'},
            'quality-gate.yml': {'pull_request', 'merge_group', 'workflow_call'},
            'release-build.yml': {'workflow_call'},
            'release-pipeline.yml': {'push', 'schedule', 'workflow_dispatch'},
            'auto-approve.yml': {'workflow_run'},
            'toolkit-drift.yml': {'workflow_call'},
        }
        expected.update({
            'auto-approve-dependencies.yml': {'pull_request_target'},
            'auto-merge.yml': {'pull_request_target', 'workflow_run', 'status', 'check_run', 'schedule', 'workflow_dispatch'},
            DEPENDENCY_APPROVAL: {'workflow_call'},
            DEPENDENCY_MERGE: {'workflow_call'},
        })
        for path in (ROOT / '.github/workflows').glob('*.yml'):
            workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
            self.assertEqual(set(workflow['on']), expected[path.name])
            if path.name not in DEPENDENCY_WORKFLOWS and path.name not in VENDORED_WORKFLOWS:
                self.assertNotIn('pull_request_target', workflow['on'])
            if path.name == 'auto-approve.yml':
                self.assertEqual(workflow['on']['workflow_run'], {'workflows': ['Quality gate'], 'types': ['completed']})
                steps = workflow['jobs']['approve']['steps']
                self.assertFalse(any('checkout' in step.get('uses', '') for step in steps))
                source = next(step['run'] for step in steps if 'run' in step)
                self.assertIn("pr['head']['sha'] == head", source)
                self.assertIn("run['conclusion'] == 'success'", source)

    def test_dependency_metadata_paths_do_not_execute_pull_request_code(self):
        root = ROOT / '.github/workflows'
        # The merge caller keeps its positive evaluator and a separate
        # cancellation-only job, so both are held to the same metadata boundary.
        callers = {
            ('auto-approve-dependencies.yml', 'auto-approve'): (DEPENDENCY_APPROVAL, {'BOT_PAT', 'APPROVAL_PAT'}),
            ('auto-merge.yml', 'auto-merge'): (DEPENDENCY_MERGE, {'BOT_PAT'}),
            ('auto-merge.yml', 'withdraw-auto-merge'): (DEPENDENCY_MERGE, {'BOT_PAT'}),
        }
        expected_jobs = {
            'auto-approve-dependencies.yml': {'auto-approve'},
            'auto-merge.yml': {'auto-merge', 'withdraw-auto-merge'},
        }
        for (filename, job_name), (target, secrets) in callers.items():
            workflow = yaml.safe_load((root / filename).read_text())
            self.assertEqual(set(workflow['jobs']), expected_jobs[filename])
            job = workflow['jobs'][job_name]
            self.assertEqual(job['uses'], './.github/workflows/' + target)
            self.assertNotIn('steps', job)
            self.assertNotIn('runs-on', job)
            self.assertEqual(job['permissions'], {'contents': 'read', 'pull-requests': 'write'})
            self.assertEqual(set(job['secrets']), secrets)
            for name, expression in job['secrets'].items():
                self.assertEqual(expression, '${{ secrets.' + name + ' }}')
            self.assertIn('github.event.pull_request.head.repo.full_name == github.repository', job['if'])
            self.assertIn('californiantiramisu', job['if'])
            self.assertIn('renovate[bot]', job['if'])
            # This public repository always uses hosted metadata execution.
            self.assertIn('github.event.repository.private &&', job['with']['runner-labels'])
            self.assertTrue(job['with']['runner-labels'].endswith('|| \'["ubuntu-24.04"]\' }}'))
        approval = yaml.safe_load((root / 'auto-approve-dependencies.yml').read_text())['jobs']['auto-approve']
        self.assertNotIn('"4alvit"', approval['if'])
        merge = yaml.safe_load((root / 'auto-merge.yml').read_text())['jobs']['auto-merge']
        self.assertTrue(merge['with']['reviewed-merge'])
        self.assertTrue(merge['with']['reviewed-single-pass'])
        self.assertTrue(merge['with']['allow-owned-bot-actions-review'])
        self.assertEqual(merge['with']['required-status-checks'], 'CI gate')
        self.assertIn('"schedule"', merge['if'])
        self.assertNotIn('withdrawal-only', merge['with'])
        self.assertTrue(merge['if'].lstrip().startswith('!('))
        withdrawal = yaml.safe_load((root / 'auto-merge.yml').read_text())['jobs']['withdraw-auto-merge']
        self.assertEqual(withdrawal['with']['withdrawal-only'], True)
        self.assertEqual(set(withdrawal['with']), {'runner-labels', 'withdrawal-only'})
        self.assertIn("github.event_name == 'pull_request_target'", withdrawal['if'])
        self.assertIn("github.event.pull_request.base.ref == github.event.repository.default_branch", withdrawal['if'])
        self.assertIn("github.event.action == 'unlabeled'", withdrawal['if'])
        for filename, job_name in [(DEPENDENCY_APPROVAL, 'auto-approve'), (DEPENDENCY_MERGE, 'auto-merge')]:
            workflow = yaml.safe_load((root / filename).read_text())
            self.assertEqual(set(workflow['jobs']), {job_name})
            job = workflow['jobs'][job_name]
            self.assertEqual(job['permissions'], {'contents': 'read', 'pull-requests': 'write'})
            self.assertIn('inputs.runner-labels', job['runs-on'])
            self.assertEqual(len(job['steps']), 2)
            for step in job['steps']:
                if 'uses' in step:
                    self.assertRegex(step['uses'], r'^step-security/harden-runner@[0-9a-f]{40}$')
                else:
                    self.assertIn('run', step)
                    self.assertIn('python3 -I', step.get('shell', '') + step['run'])
                    self.assertNotIn('${{', step['run'])
                    self.assertNotIn('actions/checkout', step['run'])
                    self.assertNotIn('download-artifact', step['run'])

    def test_vendored_merge_bundle_keeps_reviewed_contracts(self):
        """A re-render must carry withdrawal-only, the private guard and the local fixes."""
        source = (ROOT / '.github/workflows' / DEPENDENCY_MERGE).read_text()
        workflow = yaml.load(source, Loader=yaml.BaseLoader)
        inputs = workflow['on']['workflow_call']['inputs']
        self.assertEqual(inputs['withdrawal-only']['type'], 'boolean')
        self.assertEqual(inputs['withdrawal-only']['default'], 'false')
        job = workflow['jobs']['auto-merge']
        self.assertIn('inputs.withdrawal-only', job['timeout-minutes'])
        # A private repository must never fall back to hosted compute, and a
        # refused job is named rather than handed an empty label set.
        self.assertNotIn("'[]'", job['runs-on'])
        # toolkit #770: the refusal is a named label, so a job that cannot be
        # placed says so instead of resolving onto an empty label set.
        self.assertIn("'private-runner-not-configured'", job['runs-on'])
        step = next(step for step in job['steps'] if 'env' in step)
        self.assertEqual(step['env']['WITHDRAWAL_ONLY'], '${{ inputs.withdrawal-only }}')
        script = step['env']['TOOLKIT_AUTO_MERGE_SOURCE']
        # Cancellation-only is a distinct mode that cannot merge or review.
        self.assertIn('Withdrawal-only cannot be combined with merge or review modes.', script)
        self.assertIn('def cancel_from_target_event(', script)
        self.assertIn('def request_predates_event(', script)
        # Reviewed local corrections: identity binding, actual default ref, purged runs.
        self.assertIn('def merge_author_email(', script)
        self.assertIn("'--author-email', email", script)
        self.assertIn('repos/{repo}/git/ref/heads/{quote(default_branch, safe="")}', script)
        self.assertIn('def gh_api_optional(', script)
        harden = next(item['uses'] for item in job['steps'] if 'uses' in item)
        # The reviewed pin travels with the render, so read it from the workflow
        # the same revision wrote instead of keeping a second copy that a
        # toolkit pin bump would strand. A swapped-in old bundle still fails.
        gate = (ROOT / '.github/workflows/quality-gate.yml').read_text()
        reviewed = set(re.findall(r'step-security/harden-runner@[0-9a-f]{40}', gate))
        self.assertEqual(len(reviewed), 1)
        self.assertEqual(harden, reviewed.pop())

    def test_runners_do_not_mount_host_or_kubernetes_credentials(self):
        docs = list(yaml.safe_load_all((ROOT / 'deploy/github-actions-k3s/runners.yaml').read_text()))
        deployments = [doc for doc in docs if doc['kind'] == 'Deployment']
        self.assertEqual(len(deployments), 3)
        ci = [d for d in deployments if d['metadata']['name'].startswith('ha-ci-')]
        self.assertEqual(sum(d['spec']['replicas'] for d in ci), 1)
        for deployment in deployments:
            pod = deployment['spec']['template']['spec']
            self.assertFalse(pod['automountServiceAccountToken'])
            self.assertFalse(pod.get('hostNetwork', False))
            self.assertFalse(pod.get('hostPID', False))
            self.assertTrue(all('hostPath' not in volume for volume in pod['volumes']))
            self.assertEqual(pod['nodeSelector']['kubernetes.io/hostname'], 'mp')
            for container in pod['containers']:
                self.assertIn('@sha256:', container['image'])
            if deployment['metadata']['name'].startswith('ha-metadata'):
                self.assertEqual(len(pod['containers']), 1)
                self.assertTrue(pod['securityContext']['runAsNonRoot'])
                self.assertTrue(pod['containers'][0]['securityContext']['readOnlyRootFilesystem'])
                env = {item['name']: item.get('value') for item in pod['containers'][0]['env']}
                # local-path PVC roots belong to root; the runner owns this child.
                self.assertEqual(env['CONFIGURED_ACTIONS_RUNNER_FILES_DIR'], '/runner-registration/data')
            else:
                runner, docker = pod['containers']
                limits = [str(c['resources']['limits']['cpu']) for c in (runner, docker)]
                total_millicpu = sum(float(q[:-1]) if q.endswith('m') else float(q) * 1000 for q in limits)
                self.assertEqual(total_millicpu, 4000, 'The shared CI pod must retain its four-CPU ceiling')
                env = {item['name']: item.get('value') for item in runner['env']}
                for event in ('STARTED', 'COMPLETED'):
                    self.assertEqual(env['ACTIONS_RUNNER_HOOK_JOB_' + event], '/opt/runner-hooks/cleanup-docker.sh')
                self.assertIn({'name': 'runner-hooks', 'mountPath': '/opt/runner-hooks', 'readOnly': True}, runner['volumeMounts'])
                self.assertFalse(runner.get('securityContext', {}).get('privileged', False))
                self.assertEqual(docker['name'], 'docker')
                self.assertIn('--cgroup-parent="$pod_cgroup"', docker['args'][0])
                self.assertIn('cpu.max', docker['args'][0])
                volume = next(v for v in pod['volumes'] if v['name'] == 'cache')
                self.assertIn('persistentVolumeClaim', volume)
                self.assertIn({'name': 'cache', 'mountPath': '/var/lib/docker', 'subPath': 'docker'}, docker['volumeMounts'])
                for container in (runner, docker):
                    self.assertIn({'name': 'work', 'mountPath': '/runner/_work'}, container['volumeMounts'])


if __name__ == '__main__':
    unittest.main()
