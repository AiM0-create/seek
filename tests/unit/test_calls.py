"""Which links are video calls."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from seek import calls  # noqa: E402


class Calls(unittest.TestCase):
    def test_links(self):
        for url in ("https://meet.google.com/abc-defg-hij", "https://meet.google.com/abc-defg-hij?authuser=0", "https://us02web.zoom.us/j/123?pwd=x",
                    "https://teams.microsoft.com/l/meetup-join/19%3a", "https://acme.webex.com/meet/pat", "https://meet.jit.si/Room"):
            self.assertTrue(calls.is_call(url), url)
        for url in ("https://meet.google.com/", "https://zoom.us/pricing", "https://teams.microsoft.com/", "https://meet.jit.si/", "https://notzoom.us/j/1",
                    "http://meet.google.com/abc-defg-hij", "https://example.com/?u=https://zoom.us/j/1", "seek://boards", ""):
            self.assertFalse(calls.is_call(url), url)


if __name__ == "__main__":
    unittest.main()
