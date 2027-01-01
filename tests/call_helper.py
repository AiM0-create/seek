"""The call helper by itself: two of its processes in a call with each other,
with frames of a video's size and a line of text."""
import base64, json, os, queue, subprocess, sys, threading, time

from turn_server import Turn

HELPER = os.environ.get("SEEK_CALLS") or os.path.join(os.path.dirname(__file__), "..", "rust", "calls", "target", "release", "seek-calls")


class End:
    def __init__(self):
        self.p = subprocess.Popen([HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.heard, self.n, self.all = queue.Queue(), 0, []
        threading.Thread(target=lambda: [self.heard.put(json.loads(x)) for x in self.p.stdout], daemon=True).start()

    def tell(self, **v):
        self.p.stdin.write(json.dumps({"pc": "a", **v}) + "\n")
        self.p.stdin.flush()

    def ask(self, **v):
        self.n += 1
        self.tell(n=self.n, **v)
        return self.wait(lambda m: m["is"] == "answer" and m["n"] == self.n)

    def wait(self, want, s=8):
        end = time.time() + s
        for m in self.all:
            if want(m):
                return m
        while time.time() < end:
            try:
                m = self.heard.get(timeout=0.2)
            except queue.Empty:
                continue
            self.all.append(m)
            if want(m):
                return m
        raise SystemExit(f"FAIL never came; heard {[(m['is'], m.get('why')) for m in self.all][-8:]}")


a, b = End(), End()
a.tell(do="new"), b.tell(do="new")
offer = a.ask(do="offer", media=[{"kind": "audio", "dir": "sendrecv"}, {"kind": "video", "dir": "sendrecv"}], channels=[{"label": "chat"}])
answer = b.ask(do="accept", sdp=offer["sdp"])
a.ask(do="answered", sdp=answer["sdp"])
began = time.time()
a.wait(lambda m: m["is"] == "connected"), b.wait(lambda m: m["is"] == "connected")
print(f"PASS connected in {(time.time() - began) * 1000:.0f} ms")
sound, film = offer["mids"]
sent = {}
for i in range(60):
    whole = i % 30 == 0
    data = bytes([0 if whole else 1, 0, 0, 0x9D, 1, 0x2A]) + os.urandom(20000 if whole else 3000)
    sent[i] = data
    a.tell(do="frame", mid=film, t=i * 33333, d=base64.b64encode(data).decode())
    a.tell(do="frame", mid=sound, t=i * 20000, d=base64.b64encode(os.urandom(80)).decode())
    time.sleep(0.02)
last = b.wait(lambda m: m["is"] == "frame" and m["kind"] == "video" and base64.b64decode(m["d"]) == sent[59])
films = [m for m in b.all if m["is"] == "frame" and m["kind"] == "video"]
sounds = [m for m in b.all if m["is"] == "frame" and m["kind"] == "audio"]
print("PASS" if len(films) == 60 and all(base64.b64decode(m["d"]) == sent[i] for i, m in enumerate(films)) else "FAIL", "pictures", len(films), "of 60")
print("PASS" if len(sounds) >= 57 else "FAIL", "sounds", len(sounds), "of 60")
ch = a.wait(lambda m: m["is"] == "open")["ch"]
b.wait(lambda m: m["is"] == "open")
a.tell(do="send", ch=ch, d=base64.b64encode("Hello, नमस्ते".encode()).decode())
print("PASS text", base64.b64decode(b.wait(lambda m: m["is"] == "data")["d"]).decode())
late = b.ask(do="channel", label="late", protocol="p")["ch"]
b.wait(lambda m: m["is"] == "open" and m["ch"] == late)
for i in range(300):
    b.tell(do="send", ch=late, bin=True, d=base64.b64encode(bytes([i % 256]) * 4000).decode())
a.wait(lambda m: m["is"] == "open" and m["label"] == "late")
end = time.time() + 8
while time.time() < end and sum(m["is"] == "data" for m in a.all) < 300:
    try:
        a.all.append(a.heard.get(timeout=0.2))
    except queue.Empty:
        pass
got = [base64.b64decode(m["d"])[0] for m in a.all if m["is"] == "data"]
print("PASS" if got == [i % 256 for i in range(300)] else "FAIL", "a line opened by the answering side, all in order", len(got), "of 300")
b.tell(do="key", mid=film)
a.wait(lambda m: m["is"] == "key")
print("PASS a whole picture is asked for")
a.tell(do="close"), a.wait(lambda m: m["is"] == "closed")
print("PASS hung up")
for x in (a, b):
    x.p.stdin.close()
    x.p.wait(3)

# Two homes: no way but by the servers the page names.
server = Turn(outside=("203.0.113.9", 4000))


def end(**login):
    x = End()
    x.tell(do="new", relay=True)
    x.tell(do="servers", all=True, list=[{"at": server.at, "user": "seek", **login}])
    x.wait(lambda m: m["is"] == "gathered", 12)
    return x, [m["c"] for m in x.all if m["is"] == "candidate"]


def same(ok, what, *more):
    print("PASS" if ok else "FAIL", what, *more)


a, ways = end(password="made-up")
same(len(ways) == 1 and "typ relay" in ways[0], "a relay is found, and no other address is told", ways)
b, _ = end(password="made-up")
offer = a.ask(do="offer", media=[{"kind": "video", "dir": "sendrecv"}], channels=[{"label": "chat"}])
same("typ host" not in offer["sdp"], "nor is it in the offer")
answer = b.ask(do="accept", sdp=offer["sdp"])
a.ask(do="answered", sdp=answer["sdp"])
a.wait(lambda m: m["is"] == "connected"), b.wait(lambda m: m["is"] == "connected")
server.nonce = b"second"  # as real ones change theirs
film, sent = offer["mids"][0], [os.urandom(15000 if i % 30 == 0 else 3000) for i in range(60)]
for i, data in enumerate(sent):
    a.tell(do="frame", mid=film, t=i * 33333, d=base64.b64encode(bytes([i % 30 > 0, 0, 0, 0x9D, 1, 0x2A]) + data).decode())
    time.sleep(0.02)
b.wait(lambda m: m["is"] == "frame" and base64.b64decode(m["d"])[6:] == sent[59])
films = [m for m in b.all if m["is"] == "frame"]
same(len(films) == 60 and server.carried > 200, "a call by way of it: pictures", len(films), "of 60, parcels", server.carried)
a.tell(do="close"), a.wait(lambda m: m["is"] == "closed")
time.sleep(0.3)
same(server.stale + server.ended >= 1, "hanging up lets go of it", server.ended, server.stale)
c, ways = end(password="wrong")
same(not ways, "a wrong password gives none, and it isn't waited for")
d = End()
d.tell(do="new")
d.tell(do="servers", all=True, list=[{"at": server.at}])
d.wait(lambda m: m["is"] == "gathered")
ways = [m["c"] for m in d.all if m["is"] == "candidate"]
same(len(ways) == 1 and "203.0.113.9 4000 typ srflx" in ways[0], "the address outside is learnt", ways)
e = End()
e.tell(do="new"), e.tell(do="servers", all=True, list=[])
e.wait(lambda m: m["is"] == "gathered", 2)
for x in (a, b, c, d, e):
    x.p.stdin.close()
    x.p.wait(3)
