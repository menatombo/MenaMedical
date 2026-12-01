"""Headless-as-possible GUI smoke test: builds the Tk root and home screen,
navigates to a topic and a search, then destroys the window. Skipped (not
passed) when Tk is not installed or no display is available."""

import unittest

from mena_medical.services import AppServices
from tests.helpers import TempAppRoot

try:
    import tkinter
    _TK_IMPORT_ERROR = None
except ImportError as exc:  # pragma: no cover - depends on platform
    tkinter = None
    _TK_IMPORT_ERROR = exc


def _tk_usable():
    if tkinter is None:
        return False
    try:
        r = tkinter.Tk()
        r.destroy()
        return True
    except tkinter.TclError:
        return False


@unittest.skipUnless(_tk_usable(), "Tk is not available (no tkinter or no display)")
class GuiSmokeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot()
        self.services = AppServices.create(self.tmp.paths())

    def tearDown(self):
        self.services.close()
        self.tmp.cleanup()

    def test_home_topic_search_and_destroy(self):
        from mena_medical.ui.app import DEV_BANNER, run_smoke_test
        obs = run_smoke_test(self.services)
        self.assertEqual(obs["tiles"], ["Bleeding", "Burns", "Broken bones", "Sprains", "Choking", "CPR",
                                        "Poisoning", "Allergic reactions", "Head injuries"])
        self.assertEqual(obs["banner"], DEV_BANNER)
        self.assertIn("DO NOT USE IN AN EMERGENCY", obs["banner"])
        self.assertIn("Reference: ready", obs["status"])
        self.assertIn("Optional AI assistant: unavailable", obs["ai"])
        self.assertIn("SYNTHETIC TEST FIXTURE", obs["topic_text"])
        self.assertEqual(obs["search_results"], ["[SYNTHETIC] Bleeding placeholder entry 1"])
        self.assertEqual(obs["columns_at_500px"], 2)
        self.assertEqual(obs["columns_at_1200px"], 5)
        self.assertEqual(obs["final_view"], "home")
        self.assertTrue(obs["assessment"]["ok"], obs["assessment"])
        self.assertEqual(obs["assessment"]["steps"], ["q_power", "q_beeps", "c_end", "q_power"])

    def test_ui_survives_missing_reference_content(self):
        import shutil
        from mena_medical.ui.app import MenaMedicalApp
        self.services.close()
        shutil.rmtree(self.tmp.root / "knowledge")
        self.services = AppServices.create(self.tmp.paths())
        root = tkinter.Tk()
        try:
            root.withdraw()
            app = MenaMedicalApp(root, self.services)
            self.assertEqual(len(app.tile_buttons), 9)  # navigation still present
            app.show_topic("cpr")
            self.assertIn("unavailable", app.topic_text.get("1.0", "end"))
            app.run_search("anything")
            self.assertEqual(app.current_view, "search")
        finally:
            root.destroy()

    def test_keyboard_navigation_bindings(self):
        from mena_medical.ui.app import MenaMedicalApp
        root = tkinter.Tk()
        try:
            root.withdraw()
            app = MenaMedicalApp(root, self.services)
            app.tile_buttons[2].invoke()
            self.assertEqual(app.current_topic, "broken_bones")
            # Synthetic key events are not delivered to a withdrawn (unfocused)
            # window, so verify the bindings are registered and call the handlers.
            bound = root.bind()
            for seq in ("<Key-Escape>", "<Alt-Key-Left>", "<Control-Key-f>", "<Control-Key-minus>"):
                self.assertIn(seq, bound)
            self.assertIn("<Key-Return>", root.bind_class("TButton"))
            app.key_bindings["<Escape>"](None)
            self.assertEqual(app.current_view, "home")
            app.key_bindings["<Control-f>"](None)
            self.assertEqual(app.current_view, "home")
            app.change_scale(0.5)
            self.assertGreater(app.fonts["body"].cget("size"), 12)
            app.change_scale(None)
            self.assertEqual(app.fonts["body"].cget("size"), 12)
        finally:
            root.destroy()
