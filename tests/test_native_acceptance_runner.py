"""Runner guard fixtures, not OPNsense framework or HTTP acceptance."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

PATH = Path(__file__).resolve().parents[1] / 'scripts/native_boundary_acceptance.py'
spec = importlib.util.spec_from_file_location('native_acceptance_runner', PATH)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class NativeRunnerTests(unittest.TestCase):
    def test_source_preflight_refuses_mismatch_missing_and_linked_files(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / 'repo'
            installed = Path(directory) / 'installed'
            names = ['opnsense/mvc/app/' + kind + '/OPNsense/OpenWrtAdmin/fixture.php'
                     for kind in ('controllers', 'library', 'models')]
            names += ['opnsense/service/templates/OPNsense/OpenWrtAdmin/runtime.xml',
                      'opnsense/scripts/OPNsense/OpenWrtAdmin/runtime_config.py']
            for name in names:
                for path in (repo / 'src' / name, installed / name):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('synthetic source')
            result = runner.verify_installed_source(repo, installed)
            self.assertEqual(result['matched_files'], 5)
            target = installed / names[0]
            target.write_text('old installed source')
            with self.assertRaisesRegex(RuntimeError, 'mismatch'):
                runner.verify_installed_source(repo, installed)
            target.unlink()
            with self.assertRaisesRegex(RuntimeError, 'missing or linked'):
                runner.verify_installed_source(repo, installed)
            target.symlink_to(repo / 'src' / names[0])
            with self.assertRaisesRegex(RuntimeError, 'missing or linked'):
                runner.verify_installed_source(repo, installed)

    def test_preflight_only_never_runs_fixture_or_projection(self):
        output = io.StringIO()
        with patch('sys.argv', [str(PATH), '--preflight']), \
                patch.object(runner, 'preflight', return_value={'matched_files': 5}) as verify, \
                patch.object(runner, 'load_runtime') as runtime, \
                patch.object(runner.subprocess, 'run') as php, redirect_stdout(output):
            runner.main()
        verify.assert_called_once()
        runtime.assert_not_called()
        php.assert_not_called()
        self.assertFalse(json.loads(output.getvalue())['native_cases_run'])

    def test_exact_evidence_required_before_projection_and_private_temp_cleanup(self):
        good = {'native_framework_cases': 25, 'synthetic_model_save_restore': 'passed',
                'live_accounts_or_config_modified': False, 'backend_actions_dispatched': False}
        runtime = Mock()
        saved_paths = []

        def php(command, **kwargs):
            root = Path(command[-1])
            self.assertEqual(root.parent, Path('/tmp'))
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
            self.assertEqual(command[0], '/usr/local/bin/php')
            saved_paths.append(root)
            return subprocess.CompletedProcess(command, 0, json.dumps(evidence), '')

        for evidence in (None, [], 'passed', {}, dict(good, native_framework_cases=24),
                         dict(good, backend_actions_dispatched=True),
                         dict(good, live_accounts_or_config_modified=True)):
            with self.subTest(evidence=evidence), patch('sys.argv', [str(PATH)]), \
                    patch.object(runner, 'preflight', return_value={}), \
                    patch.object(runner, 'load_runtime', return_value=runtime), \
                    patch.object(runner.subprocess, 'run', side_effect=php):
                with self.assertRaisesRegex(RuntimeError, 'evidence'):
                    runner.main()
        runtime.generate.assert_not_called()
        self.assertTrue(all(not path.exists() for path in saved_paths))
        evidence = good
        model = Mock()
        model.findtext.side_effect = ['61', '60']
        runtime.read_root.return_value = model
        with patch('sys.argv', [str(PATH)]), patch.object(runner, 'preflight', return_value={}), \
                patch.object(runner, 'load_runtime', return_value=runtime), \
                patch.object(runner.subprocess, 'run', side_effect=php), \
                redirect_stdout(io.StringIO()) as output:
            runner.main()
        self.assertEqual(runtime.generate.call_count, 2)
        self.assertEqual(json.loads(output.getvalue())['native_framework_cases'], 25)
        self.assertTrue(all(not path.exists() for path in saved_paths))

    def test_failed_php_cleans_workspace_and_does_not_generate_projection(self):
        for failure in (subprocess.CalledProcessError(1, 'php'),
                        subprocess.TimeoutExpired('php', 60)):
            with self.subTest(failure=type(failure).__name__):
                roots = []
                runtime = Mock()

                def php(command, **kwargs):
                    roots.append(Path(command[-1]))
                    raise failure

                with patch('sys.argv', [str(PATH)]), \
                        patch.object(runner, 'preflight', return_value={}), \
                        patch.object(runner, 'load_runtime', return_value=runtime), \
                        patch.object(runner.subprocess, 'run', side_effect=php):
                    with self.assertRaises(type(failure)):
                        runner.main()
                runtime.generate.assert_not_called()
                self.assertEqual(len(roots), 1)
                self.assertFalse(roots[0].exists())

    def test_native_gate_fails_before_source_reads(self):
        with patch.object(runner.Path, 'is_file', return_value=False), \
                patch.object(runner, 'verify_installed_source') as verify:
            with self.assertRaisesRegex(RuntimeError, 'Native OPNsense framework required'):
                runner.preflight()
        verify.assert_not_called()
