"""Do pages keep what belongs to them with blocking on?

    python3 tests/fidelity.py [URL ...]

Opens everyday sites in a throwaway profile, once with blocking and once
without, and counts what can be seen on each: icons, pictures, buttons,
links and text. A site that loses a lot is listed for a look; losing links
and pictures alone is what blocking ads does. Needs the internet, and the
sites change by the minute, so it isn't part of run.sh. About a minute.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROFILE = tempfile.mkdtemp(prefix="seek-fidelity-")
os.environ["SEEK_PROFILE"] = PROFILE
if (HERE / ".cache" / "adblock").is_dir():
    shutil.copytree(HERE / ".cache" / "adblock", Path(PROFILE) / "data" / "adblock")
sys.path.insert(0, str(HERE.parent))

from seek import app as A  # noqa: E402
from seek.app import Gio, GLib  # noqa: E402

SITES = sys.argv[1:] or """https://searchbrowser.app/ https://en.wikipedia.org/wiki/Web_browser https://github.com/WebKit/WebKit
https://www.youtube.com/watch?v=jNQXAC9IVRw https://www.bbc.com/news https://www.theguardian.com/international https://www.reddit.com/r/linux/
https://stackoverflow.com/questions/11227809 https://www.amazon.in/ https://www.flipkart.com/ https://www.nytimes.com/
https://timesofindia.indiatimes.com/ https://www.ndtv.com/ https://www.imdb.com/title/tt0111161/ https://www.linkedin.com/
https://duckduckgo.com/?q=linux https://search.brave.com/search?q=linux https://developer.mozilla.org/en-US/docs/Web/CSS
https://www.npmjs.com/package/react https://soundcloud.com/discover https://www.microsoft.com/en-us/""".split()
AT_ONCE = 7
SETTLE_S = 9
COUNT = """(() => { const n = {};
for (const t of ["svg", "img", "button", "a"]) n[t] = [...document.querySelectorAll(t)].filter((e) =>
  e.checkVisibility() && e.getBoundingClientRect().width > 0).length;
n.text = (document.body?.innerText || "").length;
n.title = document.title; n.ua = navigator.userAgent;
n.refused = (/(unsupported|outdated|update your|not supported).{0,40}browser|browser.{0,40}(unsupported|not supported|out of date)/i
  .exec((document.body?.innerText || "").slice(0, 3000)) || [""])[0];
return JSON.stringify(n); })()"""


class Fidelity(A.SeekApp):
    def __init__(self):
        super().__init__()
        self.set_flags(self.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        self.got = {True: {}, False: {}}
        self.jobs = [(on, SITES[i:i + AT_ONCE]) for on in (True, False) for i in range(0, len(SITES), AT_ONCE)]

    def do_activate(self):
        A.SeekApp.do_activate(self)
        self.shield.when_ready(lambda: GLib.timeout_add(500, self.batch))

    def batch(self):
        if not self.jobs:
            self.quit()
            return False
        on, urls = self.jobs.pop(0)
        content = self.content
        content.for_host = lambda _host: content.blocking if on else content.plain
        w = self.windows[0]
        tabs = {}
        for url in urls:
            tabs[url] = w.open_tab(url, select=True)  # in front once, so it's laid out
        waiting = set(urls)

        def measure():
            for url, tab in tabs.items():
                def done(val, url=url):
                    self.got[on][url] = json.loads(val.to_string()) if val is not None else None
                    waiting.discard(url)
                if tab.view is None:
                    waiting.discard(url)
                else:
                    tab.run(COUNT, done)
            GLib.timeout_add(1000, finish)
            return False

        def finish():
            for tab in tabs.values():
                w.close_tab(tab, really=True)
            self.batch()
            return False

        GLib.timeout_add_seconds(SETTLE_S, measure)
        return False


t0 = time.time()
app = Fidelity()
app.run([sys.argv[0]])
bad = 0
print(f"{'site':34}{'svg':>10}{'img':>10}{'button':>10}{'a':>11}{'text':>15}   (blocking on/off)")
ua = ""
for url in SITES:
    on, off = app.got[True].get(url), app.got[False].get(url)
    name = url.split("://")[1].removeprefix("www.")[:32]
    if not on or not off or off["text"] < 200:
        print(f"{name:34}did not load ({(off or on or {}).get('title')!r})")
        continue
    ua = on["ua"]
    lost = [k for k in ("svg", "button", "text") if off[k] >= 8 and on[k] < off[k] * 0.7]
    bad += bool(lost)
    print(f"{name:34}" + "".join(f"{str(on[k]) + '/' + str(off[k]):>{n}}" for k, n in
                                 (("svg", 10), ("img", 10), ("button", 10), ("a", 11), ("text", 15)))
          + (f"   LOOK: fewer {', '.join(lost)}" if lost else "") + (f"   says: {on['refused']!r}" if on["refused"] else ""))
print(f"user agent: {ua}\n{bad} to look at, {time.time() - t0:.0f} s")
shutil.rmtree(PROFILE, ignore_errors=True)
