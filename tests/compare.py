#!/usr/bin/env python3
"""Seek's memory beside other browsers', the way Search measures its own.

    python3 tests/compare.py OUT.json [ROUNDS] [BROWSER ...]

Each run is a fresh throwaway profile; the browsers take turns. Memory is PSS
(a process's own pages and its share of the shared ones) summed over every
process the browser started, so nothing is counted twice or left out.
  empty   no site open, 30 s after launch
  five    five pages handed over at launch, 60 s after it
  asleep  Seek only: the same five with tabs set to sleep after a minute, 150 s
          after launch: the four behind are asleep, the one in front is not
"""
import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SITES = ["https://en.wikipedia.org/wiki/Web_browser", "https://www.apple.com/", "https://github.com/",
         "https://developer.mozilla.org/en-US/", "https://www.youtube.com/"]
CHROMIUM = ["--no-first-run", "--no-default-browser-check", "--password-store=basic"]
# A first-run page would be a site open.
FIREFOX = ('user_pref("browser.aboutwelcome.enabled", false);\n'
           'user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);\n'
           'user_pref("datareporting.policy.firstRunURL", "");\n'
           'user_pref("browser.shell.checkDefaultBrowser", false);\n')


def command(name, prof, urls):
    if name == "Seek":
        return [os.path.join(REPO, "seek-browser"), *urls]
    if name == "Firefox":
        with open(os.path.join(prof, "user.js"), "w") as f:
            f.write(FIREFOX)
        return ["firefox", "--no-remote", "--new-instance", "--profile", prof, *urls]
    return [{"Brave": "brave", "Chrome": "google-chrome"}[name], f"--user-data-dir={prof}", *CHROMIUM, *urls]


def family(root, prof):
    """The browser's processes: everything `root` started, and whatever names its profile."""
    parent, named = {}, {root}
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            parent[int(p)] = int(open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()[1])
            if prof.encode() in open(f"/proc/{p}/cmdline", "rb").read():
                named.add(int(p))
        except OSError:
            pass
    named.discard(os.getpid())
    while True:
        more = {p for p, up in parent.items() if up in named} - named
        if not more:
            return {p for p in named if p in parent}
        named |= more


def weigh(root, prof):
    total, unread, n = 0, 0, 0
    for p in family(root, prof):
        try:
            with open(f"/proc/{p}/smaps_rollup") as f:
                total += next(int(x.split()[1]) for x in f if x.startswith("Pss:")) / 1024
            n += 1
        except (OSError, StopIteration):
            unread += os.path.exists(f"/proc/{p}")
    return {"mb": round(total), "processes": n, "unread": unread}


def end(proc, prof):
    # A snap takes no signals from outside, but systemd ends the scope it runs
    # in: this run's own, found by its processes. One left open would also
    # share its memory with the next run and make that look lighter.
    scopes = set()
    for p in family(proc.pid, prof):
        try:
            unit = open(f"/proc/{p}/cgroup").read().strip().rsplit("/", 1)[1]
        except (OSError, IndexError):
            continue
        if unit.startswith("snap.") and unit.endswith(".scope"):
            scopes.add(unit)
    for unit in scopes:
        subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True)
    for sig, wait in ((signal.SIGTERM, 8), (signal.SIGKILL, 3)):
        for p in family(proc.pid, prof):
            try:
                os.kill(p, sig)
            except OSError:
                pass
        until = time.monotonic() + wait
        while time.monotonic() < until and family(proc.pid, prof):
            proc.poll()
            time.sleep(0.2)
    proc.poll()
    left = family(proc.pid, prof) - {proc.pid}
    if left:
        sys.exit(f"still running after its run: {sorted(left)}; the next would be weighed wrong")


def run(name, urls, wait, minutes=None):
    # Not in /tmp: a snap has one of its own there, and can't read hidden folders.
    snap = os.path.expanduser(f"~/snap/{name.lower()}/common")  # where one may write
    prof = tempfile.mkdtemp(prefix="compare-", dir=snap if os.path.isdir(snap) else os.path.join(HERE, ".cache"))
    env = dict(os.environ)
    if name == "Seek":
        os.makedirs(os.path.join(prof, "data"))
        shutil.copytree(os.path.join(HERE, ".cache", "adblock"), os.path.join(prof, "data", "adblock"))
        # Tabs, as the others open them, not a small window for each link.
        os.makedirs(os.path.join(prof, "config"), exist_ok=True)
        for d in ("data", "config"):
            with open(os.path.join(prof, d, "settings.json"), "w") as f:
                json.dump({"little_window": False, **({"sleep_after_minutes": minutes} if minutes else {})}, f)
        env.update(SEEK_PROFILE=prof, SEEK_NO_WELCOME="1", SECRET_BACKEND="file",
                   SECRET_FILE_TEST_PATH=os.path.join(prof, "k"), SECRET_FILE_TEST_PASSWORD="test")
    proc = subprocess.Popen(command(name, prof, urls), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = {}
    try:
        time.sleep(wait)
        out["loaded"] = weigh(proc.pid, prof)
    finally:
        end(proc, prof)
        shutil.rmtree(prof, ignore_errors=True)
    return out


def main():
    dest, rounds = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 3
    names = sys.argv[3:] or ["Seek", "Brave", "Chrome", "Firefox"]
    runs = {}
    for r in range(rounds):
        for kind, urls, wait in (("empty", [], 30), ("five", SITES, 60), ("asleep", SITES, 150)):
            for n in names:
                if kind == "asleep" and n != "Seek":
                    continue
                got = run(n, urls, wait, 1 if kind == "asleep" else None)["loaded"]
                runs.setdefault(kind, {}).setdefault(n, []).append(got)
                print(r + 1, kind, n, got, flush=True)
                with open(dest, "w") as f:
                    json.dump(runs, f, indent=1)
    for kind, by in runs.items():
        for n, got in by.items():
            print(f"{kind:6} {n:8} {statistics.median(g['mb'] for g in got):6.0f} MB  "
                  f"{statistics.median(g['processes'] for g in got):3.0f} processes")


if __name__ == "__main__":
    main()
