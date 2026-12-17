"""Verify the archived diff can recreate and reverse the deployed hotfix."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.patch_localtuya_cover import (
    patch_coordinator,
    patch_cover,
    patch_entity,
)

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'patches/localtuya'
PATCHERS = {
    'cover.py': patch_cover,
    'entity.py': patch_entity,
    'coordinator.py': patch_coordinator,
}


@unittest.skipUnless(os.getenv('LOCAL_TUYA_COVER_SOURCE'), 'Requires pinned LocalTuya source')
class LocalTuyaPatchArtifactTest(unittest.TestCase):
    def test_archived_diff_recreates_installed_files_and_reverses_cleanly(self):
        metadata = json.loads((KIT / 'baseline.json').read_text())
        self.assertEqual(metadata['manifest_version'], '2026.10.0')
        source_dir = Path(os.environ['LOCAL_TUYA_COVER_SOURCE']).parent
        originals = {}
        for entry in metadata['files']:
            source = (source_dir / entry['name']).read_bytes()
            self.assertEqual(
                hashlib.sha256(source).hexdigest(),
                entry['source_sha256'],
                'This artifact requires its own unmodified baseline',
            )
            originals[entry['source_path']] = source
        with tempfile.TemporaryDirectory(prefix='localtuya-patch-roundtrip-') as folder:
            subprocess.run(['git', 'init', '-q', folder], check=True)
            for entry in metadata['files']:
                source = Path(folder) / entry['source_path']
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_bytes(originals[entry['source_path']])
            artifact = str(KIT / metadata['patch_file'])
            for args in (['--check'], []):
                subprocess.run(['git', 'apply', *args, artifact], cwd=folder, check=True)
            for entry in metadata['files']:
                restored = (Path(folder) / entry['source_path']).read_bytes()
                self.assertEqual(hashlib.sha256(restored).hexdigest(), entry['patched_sha256'])
                patcher = PATCHERS[entry['name']]
                expected = patcher(originals[entry['source_path']].decode()).encode()
                self.assertEqual(restored, expected)
            subprocess.run(['git', 'apply', '--reverse', '--check', artifact], cwd=folder, check=True)
            subprocess.run(['git', 'apply', '--reverse', artifact], cwd=folder, check=True)
            for entry in metadata['files']:
                self.assertEqual(
                    (Path(folder) / entry['source_path']).read_bytes(),
                    originals[entry['source_path']],
                )


if __name__ == '__main__':
    unittest.main()
