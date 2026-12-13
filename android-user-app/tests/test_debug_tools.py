"""Device-tool regressions without installing anything on a real phone."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, PROJECT/'tools'/f'{name}.py')
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


class DebugToolsTests(unittest.TestCase):
    def install(self, flags):
        helper = module('debug_phone')
        calls = []
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sdk = root/'sdk'
            (sdk/'platform-tools').mkdir(parents=True)
            (sdk/'platform-tools/adb').touch()
            apk = root/'app/build/outputs/apk/debug/buckshots-signals-debug.apk'
            apk.parent.mkdir(parents=True)
            apk.touch()
            helper.ROOT = root
            def run(command, **kwargs):
                calls.append(command)
                output = 'List of devices attached\nphone123 device\n' if 'devices' in command else ''
                return subprocess.CompletedProcess(command, 0, stdout=output, stderr='')
            with patch.dict(os.environ, {'ANDROID_HOME': str(sdk)}), patch('sys.argv', ['debug_phone.py', *flags]), \
                 patch.object(helper.subprocess, 'run', side_effect=run), patch.object(helper.time, 'sleep'), \
                 contextlib.redirect_stdout(io.StringIO()):
                helper.main()
        return calls

    def test_default_install_preserves_server_without_usb_forwarding(self):
        calls = self.install([])
        self.assertFalse(any('reverse' in c for c in calls))
        launch = next(c for c in calls if 'start' in c)
        self.assertNotIn('debug_server', launch)

    def test_explicit_aws_connection_does_not_depend_on_usb_forwarding(self):
        calls = self.install(['--server', 'https://serialbucks.duckdns.org'])
        self.assertFalse(any('reverse' in c for c in calls))
        launch = next(c for c in calls if 'start' in c)
        self.assertIn('https://serialbucks.duckdns.org', launch)

    def test_usb_forwarding_requires_explicit_option(self):
        calls = self.install(['--usb'])
        self.assertTrue(any('reverse' in c for c in calls))
        self.assertIn('http://127.0.0.1:8001', next(c for c in calls if 'start' in c))

    def test_crash_collection_excludes_other_apps_and_does_not_restart(self):
        helper = module('collect_crash')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sdk = root/'sdk'
            (sdk/'platform-tools').mkdir(parents=True)
            (sdk/'platform-tools/adb').touch()
            helper.ROOT = root
            calls = []
            def run(command, **kwargs):
                calls.append(command)
                output = ''
                code = 0
                if 'devices' in command: output = 'List of devices attached\nphone123 device\n'
                elif 'run-as' in command: code = 1
                elif 'logcat' in command:
                    output = '\n'.join([
                        '11-12 10:00:00.000 123 123 E AndroidRuntime: Process: com.buckshots.signals, PID: 123',
                        '11-12 10:00:00.001 123 123 E AndroidRuntime: java.lang.IllegalStateException: app error',
                        '11-12 10:00:00.002 456 456 E AndroidRuntime: Process: other.app, PID: 456',
                        '11-12 10:00:00.003 456 456 E AndroidRuntime: PRIVATE OTHER APP CONTENT',
                    ])
                return subprocess.CompletedProcess(command, code, stdout=output, stderr='')
            with patch.dict(os.environ, {'ANDROID_HOME': str(sdk)}), patch('sys.argv', ['collect_crash.py']), \
                 patch.object(helper.subprocess, 'run', side_effect=run), contextlib.redirect_stdout(io.StringIO()):
                helper.main()
            report = (root/'app/build/device/buckshots-crash-report.txt').read_text()
            self.assertIn('IllegalStateException', report)
            self.assertNotIn('PRIVATE OTHER APP CONTENT', report)
            self.assertFalse(any('force-stop' in c or 'install' in c for c in calls))


if __name__ == '__main__':
    unittest.main()
