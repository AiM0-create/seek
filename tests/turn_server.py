"""A STUN and TURN server just big enough to test Seek's calls with (RFC 8489, 8656).
Strict where a real one is: no relay without the right password, and nothing carried
from an address that wasn't asked for."""
import hashlib
import hmac
import os
import selectors
import socket
import struct
import threading

MAGIC = 0x2112A442


class Turn:
    def __init__(self, user="seek", password="made-up", outside=None):
        self.user, self.password, self.outside = user, password, outside  # outside: what to say instead of the truth
        self.main = self._socket()
        self.at = f"127.0.0.1:{self.main.getsockname()[1]}"
        self.relays, self.carried, self.refused, self.stale, self.nonce, self.ended, self.asked = {}, 0, 0, 0, b"first", 0, 0
        self.look = selectors.DefaultSelector()
        self.look.register(self.main, selectors.EVENT_READ, None)
        threading.Thread(target=self._run, daemon=True).start()

    def _socket(self, host="127.0.0.1"):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind((host, 0))
        return s

    def _run(self):
        while True:
            for key, _ in self.look.select():
                data, who = key.fileobj.recvfrom(4000)
                if key.data is None:
                    self._asked(data, who)
                else:
                    relay = self.relays.get(key.data)
                    if relay and who[0] in relay["for"]:
                        self.carried += 1
                        tid = os.urandom(12)
                        self.main.sendto(self._message(0x0017, tid, [(0x0012, self._mix(who, tid)), (0x0013, data)]), key.data)

    def _mix(self, at, tid):
        ip = struct.unpack(">I", socket.inet_aton(at[0]))[0] ^ MAGIC
        return struct.pack(">BBHI", 0, 1, at[1] ^ MAGIC >> 16, ip)

    def _message(self, kind, tid, parts):
        body = b"".join(struct.pack(">HH", k, len(v)) + v + b"\0" * (-len(v) % 4) for k, v in parts)
        return struct.pack(">HHI", kind, len(body), MAGIC) + tid + body

    def _asked(self, m, who):
        self.asked += 1
        kind, _, _ = struct.unpack(">HHI", m[:8])
        tid, parts, at = m[8:20], {}, 20
        while at < len(m):
            k, n = struct.unpack(">HH", m[at:at + 4])
            parts[k] = (m[at + 4:at + 4 + n], at)
            at += 4 + n + -n % 4

        def say(kind, *more):
            self.main.sendto(self._message(kind, tid, more), who)

        def peer():
            port, ip = struct.unpack(">HI", parts[0x12][0][2:8])
            return socket.inet_ntoa(struct.pack(">I", ip ^ MAGIC)), port ^ MAGIC >> 16

        if kind == 0x0001:
            return say(0x0101, (0x0020, self._mix(self.outside or who, tid)))
        if kind == 0x0016:
            relay = self.relays.get(who)
            if relay and peer()[0] in relay["for"]:
                relay["socket"].sendto(parts[0x13][0], peer())
            else:
                self.refused += 1
            return None
        login = [(0x0014, b"home"), (0x0015, self.nonce)]
        if 0x0008 not in parts:
            return say(kind | 0x110, (0x0009, b"\0\0\4\1no"), *login)
        if parts[0x15][0] != self.nonce:
            self.stale += 1
            return say(kind | 0x110, (0x0009, b"\0\0\4\x26old"), *login)
        signed, at = parts[0x08]
        key = hashlib.md5(f"{self.user}:home:{self.password}".encode()).digest()
        whole = m[:2] + struct.pack(">H", at + 24 - 20) + m[4:at]
        if not hmac.compare_digest(hmac.new(key, whole, "sha1").digest(), signed):
            return say(kind | 0x110, (0x0009, b"\0\0\4\1no"), *login)
        if kind == 0x0003:
            if who not in self.relays:
                relay = self._socket()
                self.relays[who] = {"socket": relay, "for": set()}
                self.look.register(relay, selectors.EVENT_READ, who)
            at = self.relays[who]["socket"].getsockname()
            return say(0x0103, (0x0016, self._mix(at, tid)), (0x0020, self._mix(who, tid)), (0x000D, struct.pack(">I", 600)))
        if kind == 0x0008:
            self.relays[who]["for"].add(peer()[0])
            return say(0x0108)
        if kind == 0x0004:
            life = struct.unpack(">I", parts[0x0D][0])[0] if 0x0D in parts else 600
            if not life and who in self.relays:
                self.ended += 1
            return say(0x0104, (0x000D, struct.pack(">I", life)))
        return None
