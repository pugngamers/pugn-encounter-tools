import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("preview_start",Path(__file__).resolve().parents[1]/"engine3"/"preview_start.py")
preview=importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)

class PreviewRepair(unittest.TestCase):
    def test_actions(self):
        action=preview.dependency_action
        self.assertEqual(action([],False,False,False),"ready")
        self.assertEqual(action(["numpy"],False,False,False),"private")
        self.assertEqual(action([],False,True,False),"private")
        self.assertEqual(action(["numpy"],True,True,False),"install")
        self.assertEqual(action([],True,True,True),"ready")
        with self.assertRaises(RuntimeError):action(["numpy"],True,True,True)
    def test_global_install_forbidden(self):
        with patch.object(preview,"private_environment",return_value=False),patch.object(preview.subprocess,"call") as call:
            with self.assertRaises(RuntimeError):preview.repair_dependencies(["numpy"])
            call.assert_not_called()

if __name__=="__main__":unittest.main()
