import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import types

APP = Path(__file__).resolve().parents[1] / 'app'
spec = importlib.util.spec_from_file_location('provision_runtime', APP/'provision_runtime.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

class ProvisionTests(unittest.TestCase):
    def test_fresh_process_after_pip_and_core(self):
        with tempfile.TemporaryDirectory() as t, patch.object(p,'ROOT',Path(t)), patch.dict(sys.modules, {'requirements':types.SimpleNamespace(required_modules=['pywin32'])}), patch.object(p,'ensure_core') as core, patch.object(p.subprocess,'check_call') as call:
            marker=Path(t)/'.last-requirements-check';marker.write_text('stale')
            p.main()
            self.assertFalse(marker.exists())
            self.assertEqual(call.call_count,2)
            self.assertIn('pip',call.call_args_list[0].args[0])
            self.assertEqual(call.call_args_list[1].args[0],[sys.executable,str(APP/'provision_runtime.py'),'--verify-only'])
            core.assert_called_once()
    def test_failed_install_never_verifies(self):
        with tempfile.TemporaryDirectory() as t, patch.object(p,'ROOT',Path(t)), patch.dict(sys.modules, {'requirements':types.SimpleNamespace(required_modules=['pywin32'])}), patch.object(p,'ensure_core') as core, patch.object(p.subprocess,'check_call',side_effect=subprocess.CalledProcessError(1,'pip')) as call:
            with self.assertRaises(subprocess.CalledProcessError):p.main()
            self.assertEqual(call.call_count,1);core.assert_not_called()
    def test_real_interpreter_processes_new_pth(self):
        # Synthetic wheel layout reproduces the startup-hook issue without Windows binaries.
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); v=root/'venv'; subprocess.check_call([sys.executable,'-m','venv','--without-pip',str(v)])
            exe=v/('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
            shutil.copy(APP/'provision_runtime.py', root/'provision_runtime.py')
            (root/'release_signatures.py').write_text('def runtime_self_test(): pass\n')
            (root/'requirements.py').write_text('required_modules=[]\ndef get_requirements_hash():return "verified"\n')
            for name in ('tkinter','mgba','psutil','sounddevice'):(root/(name+'.py')).touch()
            (root/'PIL').mkdir();(root/'PIL/__init__.py').touch();(root/'PIL/ImageTk.py').touch()
            (root/'driver.py').write_text('''import sys,sysconfig,subprocess,importlib.util\nfrom pathlib import Path\nimport provision_runtime as p\nsite=Path(sysconfig.get_path('purelib')); native=site/'synthetic_win32';native.mkdir()\nfor n in ('win32api','pythoncom'):(native/(n+'.py')).touch()\n(native/'win32com').mkdir();(native/'win32com/__init__.py').touch();(native/'win32com/client.py').touch()\n(site/'synthetic_win32.pth').write_text('synthetic_win32\\n')\nassert importlib.util.find_spec('win32api') is None\ntry:p.verify_runtime()\nexcept ModuleNotFoundError as exc:assert exc.name=='win32api'\nelse:raise AssertionError('Old process unexpectedly verified')\nassert not (p.ROOT/'.last-requirements-check').exists()\nsubprocess.check_call([sys.executable,str(p.ROOT/'provision_runtime.py'),'--verify-only'],cwd=p.ROOT)\nassert (p.ROOT/'.last-requirements-check').read_text()=='verified'\n''')
            subprocess.check_call([str(exe),str(root/'driver.py')],cwd=root)
