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


if __name__ == "__main__":
    unittest.main()
