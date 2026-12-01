"""Startup consent prompt for optional session saving, the approved retention
bounds, and the non-interactive headless paths. Synthetic content only."""

import contextlib
import io
import json
import unittest
from datetime import datetime, timedelta, timezone

from mena_medical import cli
from mena_medical.config import (DEFAULT_SESSION_RETENTION_DAYS, MAX_SESSION_RETENTION_DAYS, load_settings,
                                 parse_settings)
from mena_medical.services import CONSENT_ACCEPTED, CONSENT_DECLINED, CONSENT_NOT_ASKED, AppServices
from mena_medical.sessions import SessionStore
from tests.helpers import REAL_ROOT, TempAppRoot
from tests.test_gui_smoke import _tk_usable

if _tk_usable():
    import tkinter
    from mena_medical.assessment.audit import IDENTITY_NOTICE
    from mena_medical.ui.app import CONTENT_LABEL, DEV_BANNER, MenaMedicalApp, run_smoke_test
    from mena_medical.ui.consent import ACCEPT_LABEL, DECLINE_LABEL


def allow_persistence(tmp, **extra):
    settings = {"session_persistence_enabled": True}
    settings.update(extra)
    (tmp.root / "config" / "settings.local.json").write_text(json.dumps(settings), encoding="utf-8")


class RetentionApprovalTests(unittest.TestCase):
    """Approved: 7-day default, 30-day maximum; out-of-range values are rejected
    (the safe default is used and a warning is reported)."""

    def test_approved_values(self):
        self.assertEqual(DEFAULT_SESSION_RETENTION_DAYS, 7)
        self.assertEqual(MAX_SESSION_RETENTION_DAYS, 30)
        shipped = load_settings(REAL_ROOT / "config" / "settings.json")
        self.assertEqual(shipped.session_retention_days, 7)
        self.assertFalse(shipped.session_persistence_enabled)
        self.assertFalse(shipped.warnings)

    def test_in_range_values_accepted(self):
        for days in (1, 7, 29, 30):
            st = parse_settings({"session_retention_days": days})
            self.assertEqual(st.session_retention_days, days)
            self.assertFalse(st.warnings, days)

    def test_out_of_range_values_rejected_safely(self):
        for bad in (0, -1, -30, 31, 365, 10 ** 12, 7.0, 3.5, "7", "", None, True, False, [7], {"d": 7},
                    float("inf"), float("nan")):
            st = parse_settings({"session_retention_days": bad})
            self.assertEqual(st.session_retention_days, DEFAULT_SESSION_RETENTION_DAYS, repr(bad))
            self.assertLessEqual(st.session_retention_days, MAX_SESSION_RETENTION_DAYS)
            self.assertTrue(st.warnings, repr(bad))

    def test_local_override_cannot_exceed_maximum(self):
        tmp = TempAppRoot()
        try:
            allow_persistence(tmp, session_retention_days=90)
            svc = AppServices.create(tmp.paths())
            try:
                self.assertEqual(svc.settings.session_retention_days, DEFAULT_SESSION_RETENTION_DAYS)
                self.assertTrue(any("retention" in w.lower() for w in svc.status.warnings))
            finally:
                svc.close()
        finally:
            tmp.cleanup()


class ConsentServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot()
        allow_persistence(self.tmp)
        self.svc = AppServices.create(self.tmp.paths())
        self.db = self.svc.paths.session_database_file

    def tearDown(self):
        self.svc.close()
        self.tmp.cleanup()

    def test_allowed_is_not_enabled(self):
        self.assertTrue(self.svc.consent_required)
        self.assertEqual(self.svc.persistence_consent, CONSENT_NOT_ASKED)
        self.assertIsNone(self.svc.session_store)
        self.assertFalse(self.db.exists())

    def test_decline_is_memory_only_and_noted_without_personal_data(self):
        self.svc.decline_persistence_consent()
        self.assertEqual(self.svc.persistence_consent, CONSENT_DECLINED)
        self.assertFalse(self.svc.consent_required)
        self.assertIsNone(self.svc.session_store)
        self.assertFalse(self.db.exists())
        self.assertEqual(len(self.svc.lifecycle_notes), 1)
        note = self.svc.lifecycle_notes[0]
        self.assertEqual(set(note), {"kind", "mechanism", "recorded_at"})
        self.assertEqual((note["kind"], note["mechanism"]), ("persistence_consent_declined", "startup_prompt"))
        self.assertIn("declined", self.svc.status.session_persistence)

    def test_accept_opens_store_and_records_note(self):
        msg = self.svc.accept_persistence_consent()
        self.assertIn("7 days", msg)
        self.assertEqual(self.svc.persistence_consent, CONSENT_ACCEPTED)
        self.assertIsNotNone(self.svc.session_store)
        notes = self.svc.session_store.lifecycle_notes()
        self.assertEqual([(n["kind"], n["mechanism"]) for n in notes],
                         [("persistence_consent_accepted", "startup_prompt")])
        self.assertEqual(set(notes[0]), {"kind", "mechanism", "recorded_at", "expires_at"})
        self.svc.disable_session_persistence()
        store = SessionStore.open(self.db, self.svc.engine, self.svc.repository.pathway_definition_sha256)
        try:
            self.assertEqual([n["kind"] for n in store.lifecycle_notes()],
                             ["persistence_consent_accepted", "persistence_stopped"])
        finally:
            store.close()

    def test_consent_applies_to_one_run_only(self):
        self.svc.accept_persistence_consent()
        self.svc.close()
        self.assertTrue(self.db.exists())
        second = AppServices.create(self.tmp.paths())
        try:
            self.assertEqual(second.persistence_consent, CONSENT_NOT_ASKED)
            self.assertTrue(second.consent_required)
            self.assertIsNone(second.session_store)  # the existing file is not reopened for writing
        finally:
            second.close()

    def test_store_failure_on_accept_stays_memory_only(self):
        self.db.parent.mkdir(parents=True, exist_ok=True)
        self.db.write_bytes(b"not a database at all" * 50)
        msg = self.svc.accept_persistence_consent()
        self.assertIn("could not be turned on", msg)
        self.assertIsNone(self.svc.session_store)
        self.assertEqual(self.db.read_bytes(), b"not a database at all" * 50)  # left untouched

    def test_lifecycle_notes_follow_retention_and_delete_all(self):
        self.svc.accept_persistence_consent()
        store = self.svc.session_store
        self.assertEqual(len(store.lifecycle_notes()), 1)
        store._now = lambda: datetime.now(timezone.utc) + timedelta(days=8)
        store.purge_expired()
        self.assertEqual(store.lifecycle_notes(), [])
        store._now = lambda: datetime.now(timezone.utc)
        store.record_lifecycle_note("persistence_consent_accepted")
        store.delete_all()
        self.assertEqual(store.lifecycle_notes(), [])

    def test_config_disabled_never_prompts(self):
        tmp = TempAppRoot()
        try:
            svc = AppServices.create(tmp.paths())
            try:
                self.assertFalse(svc.consent_required)
                svc.accept_persistence_consent()
                self.assertIsNone(svc.session_store)
                self.assertFalse(svc.paths.session_database_file.exists())
            finally:
                svc.close()
        finally:
            tmp.cleanup()


class HeadlessPathTests(unittest.TestCase):
    """--status and --smoke-test never prompt and never save, even when the
    configuration allows persistence."""

    def setUp(self):
        self.tmp = TempAppRoot()
        allow_persistence(self.tmp)
        self.data = self.tmp.root / "data"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out = io.StringIO()
        import mena_medical.paths as paths_mod
        original = paths_mod.AppPaths.discover

        def discover(root=None, data_dir=None, env=None):
            return original(root=self.tmp.root, data_dir=data_dir, env={})
        paths_mod.AppPaths.discover = staticmethod(discover)
        try:
            with contextlib.redirect_stdout(out):
                code = cli.main(list(args))
        finally:
            paths_mod.AppPaths.discover = original
        return code, out.getvalue()

    def test_status_is_non_interactive(self):
        code, out = self.run_cli("--status")
        self.assertEqual(code, 0)
        self.assertIn("never prompt", out)
        self.assertFalse((self.data / "sessions.sqlite3").exists())

    @unittest.skipUnless(_tk_usable(), "Tk is not available")
    def test_smoke_test_is_non_interactive(self):
        code, out = self.run_cli("--smoke-test")
        self.assertEqual(code, 0, out)
        self.assertIn("GUI smoke test: PASS", out)
        self.assertIn("startup consent prompt shown: no", out)
        self.assertFalse((self.data / "sessions.sqlite3").exists())

    @unittest.skipUnless(_tk_usable(), "Tk is not available")
    def test_run_smoke_test_reports_no_prompt(self):
        svc = AppServices.create(self.tmp.paths())
        try:
            obs = run_smoke_test(svc)
            self.assertFalse(obs["consent_prompted"])
            self.assertFalse(obs["session_store_open"])
            self.assertIsNone(svc.session_store)
        finally:
            svc.close()


@unittest.skipUnless(_tk_usable(), "Tk is not available (no tkinter or no display)")
class ConsentDialogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot()
        allow_persistence(self.tmp)
        self.svc = AppServices.create(self.tmp.paths())
        self.db = self.svc.paths.session_database_file
        self.root = tkinter.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()
        self.svc.close()
        self.tmp.cleanup()

    def launch(self, request_consent=True):
        self.app = MenaMedicalApp(self.root, self.svc, request_consent=request_consent)
        self.root.update()
        return self.app.consent_dialog

    def test_prompt_shown_only_for_interactive_launch(self):
        self.assertIsNone(self.launch(request_consent=False))
        self.assertIsNone(self.svc.session_store)

    def test_no_prompt_when_config_disables(self):
        tmp = TempAppRoot()
        svc = AppServices.create(tmp.paths())
        try:
            app = MenaMedicalApp(self.root, svc, request_consent=True)
            self.assertIsNone(app.consent_dialog)
        finally:
            svc.close()
            tmp.cleanup()

    def test_dialog_content_and_warnings(self):
        dlg = self.launch()
        t = dlg.visible_text()
        for needed in (DEV_BANNER, CONTENT_LABEL, "7 days", "30 days", "delete one saved session",
                       "physical erasure", "not encrypted", "this run only", "Nothing is sent anywhere",
                       IDENTITY_NOTICE, DECLINE_LABEL, ACCEPT_LABEL):
            self.assertIn(needed, t)
        self.assertFalse(self.db.exists())

    def test_decline_is_default_focus_and_first_in_tab_order(self):
        dlg = self.launch()
        self.assertIs(dlg.default_button, dlg.decline_button)
        self.assertEqual(str(dlg.top.focus_lastfor()), str(dlg.decline_button))
        self.assertEqual(str(dlg.decline_button.tk_focusNext()), str(dlg.accept_button))

    def test_enter_on_default_focus_declines(self):
        dlg = self.launch()
        dlg.decline_button.focus_force()
        self.root.update()
        dlg.decline_button.event_generate("<Return>")
        self.root.update()
        self.assertEqual(dlg.result, "declined")
        self.assertFalse(self.db.exists())

    def test_escape_declines(self):
        dlg = self.launch()
        # Even with focus moved to Accept. Tk routes key events to the focused widget, so
        # move focus there first (on Windows an unfocused target receives nothing).
        dlg.accept_button.focus_force()
        self.root.update()
        self.assertIn("<Key-Escape>", dlg.top.bind())
        dlg.accept_button.event_generate("<Escape>")
        self.root.update()
        self.assertEqual(dlg.result, "declined")
        self.assertEqual(self.svc.persistence_consent, CONSENT_DECLINED)
        self.assertFalse(self.db.exists())

    def test_window_close_declines(self):
        dlg = self.launch()
        handler = dlg.top.protocol("WM_DELETE_WINDOW")
        self.root.tk.call(handler)
        self.assertEqual(dlg.result, "declined")
        self.assertIsNone(self.svc.session_store)
        self.assertFalse(self.db.exists())

    def test_keyboard_accept_with_tab_and_space(self):
        dlg = self.launch()
        nxt = self.root.nametowidget(str(dlg.decline_button.tk_focusNext()))
        self.assertIs(nxt, dlg.accept_button)
        nxt.focus_force()
        self.root.update()
        nxt.event_generate("<space>")
        self.root.update()
        self.assertEqual(dlg.result, "accepted")
        self.assertTrue(self.db.exists())
        self.assertIn("on for this run", self.app.persistence_label.cget("text"))
        self.app.assessment.show_picker()
        self.assertIn("saved", self.app.assessment.persistence_buttons)

    def test_decision_recorded_once(self):
        dlg = self.launch()
        dlg.decline()
        dlg.accept()  # a second activation cannot flip the decision
        self.assertEqual(dlg.result, "declined")
        self.assertEqual([n["kind"] for n in self.svc.lifecycle_notes], ["persistence_consent_declined"])

    def test_declined_picker_offers_no_opt_in(self):
        dlg = self.launch()
        dlg.decline()
        self.app.assessment.show_picker()
        self.assertEqual(self.app.assessment.persistence_buttons, {})
        self.assertIn("declined at startup", self.app.assessment.visible_text())


if __name__ == "__main__":
    unittest.main()
