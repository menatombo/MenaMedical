"""QA pass: offline guard. Every workflow (startup, assessment, references,
consent, session save/restore/delete, CLI --status and --smoke-test) runs with
all network entry points replaced by functions that record and refuse. No
call may be attempted. Synthetic content only."""

import json
import socket
import subprocess
import sys
import tempfile
import unittest

from mena_medical.services import AppServices
from tests.helpers import REAL_ROOT, TempAppRoot, operator
from tests.test_gui_smoke import _tk_usable

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
OP = operator()

GUARD = """
import socket, sys
def _refuse(*a, **k):
    sys.stderr.write("NETWORK ATTEMPT\\n")
    raise OSError("network disabled by the offline guard")
for _name in ("socket", "create_connection", "getaddrinfo", "gethostbyname", "socketpair", "create_server"):
    if hasattr(socket, _name):
        setattr(socket, _name, _refuse)
"""


class OfflineGuard:
    NAMES = ("socket", "create_connection", "getaddrinfo", "gethostbyname", "create_server")

    def __enter__(self):
        self.calls, self.saved = [], {}
        for name in self.NAMES:
            if hasattr(socket, name):
                self.saved[name] = getattr(socket, name)
                setattr(socket, name, self._refuse(name))
        return self

    def _refuse(self, name):
        def refuse(*a, **k):
            self.calls.append(name)
            raise OSError("network disabled by the offline guard")
        return refuse

    def __exit__(self, *exc):
        for name, value in self.saved.items():
            setattr(socket, name, value)
        return False


class OfflineWorkflowTests(unittest.TestCase):
    def test_full_workflow_offline(self):
        tmp = TempAppRoot()
        (tmp.root / "config" / "settings.local.json").write_text(
            json.dumps({"session_persistence_enabled": True}), encoding="utf-8")
        try:
            with OfflineGuard() as guard:
                svc = AppServices.create(tmp.paths())
                try:
                    self.assertTrue(svc.status.reference_ready)
                    e = svc.engine
                    s = e.submit(e.submit(e.start(*ROBOT), "q_power", "on"), "q_beeps", 16)
                    s = e.acknowledge_escalation(s, "esc_beeps", OP)
                    s = e.request_correction(s, "q_beeps", 3, "accidental_selection", OP).state
                    svc.repository.resolve_finding_references(*ROBOT, "escalation", "esc_beeps")
                    svc.repository.search("amber")
                    svc.accept_persistence_consent()
                    svc.session_store.save(s)
                    self.assertEqual(svc.session_store.load(s.session_id).state.to_dict(), s.to_dict())
                    svc.session_store.delete(s.session_id)
                    svc.inference.availability()
                    if _tk_usable():
                        import tkinter
                        from mena_medical.ui.app import MenaMedicalApp, run_smoke_test
                        root = tkinter.Tk()
                        root.withdraw()
                        try:
                            svc.disable_session_persistence()
                            svc.persistence_consent = "not_asked"
                            app = MenaMedicalApp(root, svc, request_consent=True)
                            app.consent_dialog.decline()
                        finally:
                            root.destroy()
                        self.assertTrue(run_smoke_test(svc)["assessment"]["ok"])
                finally:
                    svc.close()
            self.assertEqual(guard.calls, [])
        finally:
            tmp.cleanup()

    def run_cli_guarded(self, *args):
        with tempfile.TemporaryDirectory(prefix="mena offline ") as data:
            code = GUARD + ("import sys; sys.path.insert(0, sys.argv[1])\n"
                            "from mena_medical.cli import main\n"
                            "sys.exit(main(sys.argv[2:]))\n")
            out = subprocess.run([sys.executable, "-B", "-c", code, str(REAL_ROOT), "--data-dir", data, *args],
                                 capture_output=True, text=True, timeout=180, cwd=str(REAL_ROOT))
        self.assertNotIn("NETWORK ATTEMPT", out.stderr)
        return out

    def test_cli_status_offline(self):
        out = self.run_cli_guarded("--status")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Reference: ready", out.stdout)

    @unittest.skipUnless(_tk_usable(), "Tk is not available")
    def test_cli_smoke_test_offline(self):
        out = self.run_cli_guarded("--smoke-test")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("GUI smoke test: PASS", out.stdout)


if __name__ == "__main__":
    unittest.main()
