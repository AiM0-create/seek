"""The call helper by itself: two of its processes in a call with each other,
with frames of a video's size and a line of text."""
import base64, json, os, queue, subprocess, sys, threading, time

HELPER = os.path.join(os.path.dirname(__file__), "..", "rust", "calls", "target", "release", "seek-calls")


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
