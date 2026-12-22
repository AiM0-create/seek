import base64
import os
import tempfile
import unittest

os.environ["SEEK_PROFILE"] = tempfile.mkdtemp()
os.environ.setdefault("GDK_BACKEND", "x11")

from seek.tab import Tab  # noqa: E402


class TabRecordTests(unittest.TestCase):
    def test_old_session_record_restores(self):
        self.assertIsNone(Tab.decode_state({"url": "https://a.b", "state": "not-base64!"}))

    def test_missing_state(self):
        self.assertIsNone(Tab.decode_state({"url": "https://a.b"}))

    def test_good_state_decodes(self):
        b = Tab.decode_state({"state": base64.b64encode(b"abc").decode()})
        self.assertEqual(b.get_data(), b"abc")


class _Win:
    def __init__(self):
        from seek.loadqueue import LoadQueue

        class App:
            pass

        self.app = App()
        self.app.load_queue = LoadQueue(1)
        self.active = None
        self.session_calls = []

        class Profile:
            pass

        self.profile = Profile()
        calls = self.session_calls

        class Session:
            def allow_tls_certificate_for_host(s, cert, host):
                calls.append((cert, host))

        self.profile.session = Session()

    def on_screen(self, tab):
        return self.active is tab

    def __getattr__(self, name):
        return lambda *a, **k: None


class SlotTests(unittest.TestCase):
    def test_tls_go_back_releases_slot(self):
        w = _Win()
        t = Tab(w, "https://x.test")
        w.app.load_queue.ask(id(t), lambda: None, visible=True)
        self.assertIn(id(t), w.app.load_queue.running)
        t._tls_answer(object(), "cert", "x.test", "https://x.test", "back")
        self.assertNotIn(id(t), w.app.load_queue.running)
        self.assertEqual(w.session_calls, [])

    def test_sleeping_queued_tab_leaves_queue(self):
        w = _Win()
        q = w.app.load_queue
        q.ask("other", lambda: None, visible=False)  # fills the one slot
        t = Tab(w, "https://x.test")
        started = []
        t._wake_now = lambda: started.append(1)
        t.wake()  # queued, not started
        self.assertIn(id(t), q._waiting)
        t.sleep()
        self.assertNotIn(id(t), q._waiting)
        q.done("other")
        self.assertEqual(started, [])

    def test_active_wake_asks_visible(self):
        w = _Win()
        q = w.app.load_queue
        q.ask("other", lambda: None, visible=False)
        t = Tab(w, "https://x.test")
        w.active = t
        t._wake_now = lambda: None
        t.wake()
        self.assertIn(id(t), q.running)


if __name__ == "__main__":
    unittest.main()
