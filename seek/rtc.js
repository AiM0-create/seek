// RTCPeerConnection for an engine built without it. The page codes and decodes
// its own pictures and sound (WebCodecs); the network is Seek's call helper
// (call-helper), reached through rtc-door.js. The part of the standard that
// calls between two people use; what's missing is said in docs/developing.md.
(function () {
  'use strict';
  if (window.RTCPeerConnection || !window.isSecureContext || !window.VideoEncoder || !window.AudioEncoder) return;

  const pipe = new MessageChannel(), door = pipe.port1, calls = new Map(), asked = new Map();
  let count = 0;
  // Either side may be there first: the two worlds' scripts run in no set order.
  const knock = () => document.dispatchEvent(new MessageEvent("seek-call-door", { ports: [pipe.port2] }));
  document.addEventListener("seek-call-ready", knock, { once: true });
  knock();
  const tell = (pc, what, data) => door.postMessage({ pc: pc._id, ...what }, data ? [data] : []), ask = (pc, what) => new Promise((yes, no) => {
    const n = ++count;
    asked.set(n, [yes, no]);
    tell(pc, { n, ...what });
  });
  door.onmessage = ({ data: m }) => {
    if (m.is === "answer") {
      const [yes, no] = asked.get(m.n) || [];
      asked.delete(m.n);
      if (yes) m.why ? no(new DOMException(m.why, "OperationError")) : yes(m);
      return;
    }
    const pc = calls.get(m.pc);
    if (pc) pc._heard(m);
  };

  // An event and its on… property, as every interface here has them.
  const Heard = (...names) => {
    const C = class extends EventTarget {};
    for (const name of names) {
      const key = Symbol(name);
      Object.defineProperty(C.prototype, "on" + name, {
        configurable: true, enumerable: true,
        get() { return this[key] || null; },
        set(fn) {
          if (!this[key]) this.addEventListener(name, (e) => this[key] && this[key].call(this, e));
          this[key] = typeof fn === "function" ? fn : null;
        },
      });
    }
    return C;
  };
  const fire = (on, name, more) => on.dispatchEvent(Object.assign(new Event(name), more));

  // -- what goes out ---------------------------------------------------------------

  // A face has to move well, a shared screen has to be read.
  const FACE = { fps: 30, widest: 1280, bits: 2.2, most: 2000000 }, SHARED = { fps: 15, widest: 1920, bits: 1.6, most: 3500000 };
  const isScreen = (track) => !!track.getSettings().displaySurface || track.contentHint === "detail" || track.contentHint === "text";

  class Filmer {
    constructor(track, out) {
      this.track = track; this.out = out; this.whole = true; this.as = isScreen(track) ? SHARED : FACE; this.video = document.createElement("video");
      this.video.muted = true; this.video.playsInline = true;
      this.video.srcObject = new MediaStream([track]);
      this.video.play().catch(() => {});
      this.canvas = document.createElement("canvas"); this.pen = this.canvas.getContext("2d");
      this.began = performance.now();
      this.timer = setInterval(() => this.take(), 1000 / this.as.fps);
    }
    make(w, h) {
      if (this.coder && this.coder.state !== "closed") this.coder.close();
      this.canvas.width = w; this.canvas.height = h; this.whole = true;
      this.coder = new VideoEncoder({
        output: (k) => { const b = new Uint8Array(k.byteLength); k.copyTo(b); this.out(b.buffer, Math.round(k.timestamp)); },
        error: () => { this.coder = null; },
      });
      this.coder.configure({ codec: "vp8", width: w, height: h, framerate: this.as.fps, latencyMode: "realtime",
        bitrate: Math.min(this.as.most, Math.max(200000, Math.round(w * h * this.as.bits))) });
    }
    take() {
      const v = this.video;
      if (!v.videoWidth || this.track.readyState !== "live") return;
      const s = Math.min(1, this.as.widest / v.videoWidth), w = Math.round(v.videoWidth * s / 2) * 2, h = Math.round(v.videoHeight * s / 2) * 2;
      if (!this.coder || this.canvas.width !== w || this.canvas.height !== h) this.make(w, h);
      if (this.coder.encodeQueueSize > 2) return; // behind: this one is left out
      if (this.track.enabled) this.pen.drawImage(v, 0, 0, w, h);
      else { this.pen.fillStyle = "#000"; this.pen.fillRect(0, 0, w, h); }
      const f = new VideoFrame(this.canvas, { timestamp: Math.round((performance.now() - this.began) * 1000) });
      this.coder.encode(f, { keyFrame: this.whole });
      this.whole = false;
      f.close();
    }
    stop() {
      clearInterval(this.timer);
      this.video.srcObject = null;
      if (this.coder && this.coder.state !== "closed") this.coder.close();
    }
  }

  let shared = null;
  const sound = () => {
    shared = shared || new AudioContext({ sampleRate: 48000 });
    if (shared.state !== "running") shared.resume().catch(() => {});
    return shared;
  };
  addEventListener("pointerdown", () => shared && sound(), true);

  class Recorder {
    constructor(track, out) {
      const ctx = sound();
      this.track = track; this.at = 0;
      this.coder = new AudioEncoder({
        output: (k) => { const b = new Uint8Array(k.byteLength); k.copyTo(b); out(b.buffer, Math.round(k.timestamp)); }, error: () => {},
      });
      this.coder.configure({ codec: "opus", sampleRate: 48000, numberOfChannels: 1, bitrate: 32000 });
      this.source = ctx.createMediaStreamSource(new MediaStream([track]));
      // Old, but it needs no script of its own to load, which a site's rules could refuse.
      this.tap = ctx.createScriptProcessor(1024, 1, 1);
      this.tap.onaudioprocess = (e) => {
        if (this.coder.state !== "configured") return;
        const data = new Float32Array(track.enabled ? e.inputBuffer.getChannelData(0) : 1024);
        const a = new AudioData({ format: "f32", sampleRate: 48000, numberOfFrames: 1024, numberOfChannels: 1, timestamp: Math.round(this.at / 0.048), data });
        this.at += 1024;
        this.coder.encode(a);
        a.close();
      };
      this.source.connect(this.tap);
      this.tap.connect(ctx.destination); // silent: nothing is written to its output
    }
    stop() {
      this.source.disconnect(); this.tap.disconnect(); this.tap.onaudioprocess = null;
      if (this.coder.state !== "closed") this.coder.close();
    }
  }

  // -- what comes in ---------------------------------------------------------------

  class Screen {
    constructor(want) {
      this.canvas = document.createElement("canvas"); this.canvas.width = 640; this.canvas.height = 360;
      this.pen = this.canvas.getContext("2d");
      this.track = this.canvas.captureStream().getVideoTracks()[0];
      this.want = want; this.ready = false; this.wanted = 0; this.frames = 0;
    }
    beg() {
      if (performance.now() - this.wanted < 500) return;
      this.wanted = performance.now();
      this.want();
    }
    make() {
      this.coder = new VideoDecoder({
        output: (f) => {
          if (this.canvas.width !== f.displayWidth || this.canvas.height !== f.displayHeight) {
            this.canvas.width = f.displayWidth; this.canvas.height = f.displayHeight;
          }
          this.pen.drawImage(f, 0, 0);
          this.frames++;
          f.close();
        },
        error: () => { this.coder = null; this.ready = false; this.beg(); },
      });
      this.coder.configure({ codec: "vp8" });
    }
    take(m) {
      const key = !(new Uint8Array(m.data, 0, 1)[0] & 1);
      if (!m.whole && !key) this.ready = false; // a piece was lost: from the next whole picture on
      if (key) this.ready = true;
      if (!this.ready) return this.beg();
      if (!this.coder) this.make();
      this.coder.decode(new EncodedVideoChunk({ type: key ? "key" : "delta", timestamp: m.t, data: m.data }));
    }
    stop() { if (this.coder && this.coder.state !== "closed") this.coder.close(); this.track.stop(); }
  }

  const AHEAD = 0.06, TOO_LATE = 0.35; // seconds of sound held, against an uneven network

  class Speaker {
    constructor() {
      const ctx = sound();
      this.ctx = ctx; this.next = 0; this.frames = 0;
      this.out = ctx.createMediaStreamDestination();
      this.track = this.out.stream.getAudioTracks()[0];
      this.coder = new AudioDecoder({ output: (a) => this.play(a), error: () => {} });
      this.coder.configure({ codec: "opus", sampleRate: 48000, numberOfChannels: 1 });
    }
    play(a) {
      const n = a.numberOfFrames, b = this.ctx.createBuffer(1, n, a.sampleRate), now = this.ctx.currentTime;
      a.copyTo(b.getChannelData(0), { planeIndex: 0, format: "f32-planar" });
      a.close();
      this.frames++;
      if (this.next < now) this.next = now + AHEAD;
      if (this.next > now + TOO_LATE) return; // too far behind the talk: this bit is left out
      const s = this.ctx.createBufferSource();
      s.buffer = b;
      s.connect(this.out);
      s.start(this.next);
      this.next += b.duration;
    }
    take(m) { if (this.coder.state === "configured") this.coder.decode(new EncodedAudioChunk({ type: "key", timestamp: m.t, data: m.data })); }
    stop() { if (this.coder.state !== "closed") this.coder.close(); this.track.stop(); }
  }

  // -- the parts of a call ------------------------------------------------------------

  const CAN = { audio: { codecs: [{ mimeType: "audio/opus", clockRate: 48000, channels: 2 }], headerExtensions: [] },
    video: { codecs: [{ mimeType: "video/VP8", clockRate: 90000 }], headerExtensions: [] } };
  const can = (kind) => (CAN[kind] ? structuredClone(CAN[kind]) : null);

  class RTCRtpSender {
    constructor(pc, kind) { this._pc = pc; this._kind = kind; this.track = null; this.dtmf = null; this.transport = null; this._streams = []; this._set = { encodings: [{ active: true }] }; }
    static getCapabilities(kind) { return can(kind); }
    async replaceTrack(track) {
      if (track && track.kind !== this._kind) throw new TypeError("Another kind of track");
      this.track = track; this._pc._pump();
    }
    getParameters() { return { ...structuredClone(this._set), codecs: can(this._kind).codecs, headerExtensions: [], rtcp: {}, transactionId: "1" }; }
    async setParameters(p) { this._set.encodings = structuredClone(p.encodings || this._set.encodings); this._pc._pump(); }
    setStreams(...s) { this._streams = s; }
    getStats() { return this._pc.getStats(); }
  }
  class RTCRtpReceiver {
    constructor(pc, kind, want) { this._pc = pc; this._end = kind === "audio" ? new Speaker() : new Screen(want); this.track = this._end.track; this.transport = null; }
    static getCapabilities(kind) { return can(kind); }
    getParameters() { return { codecs: can(this.track.kind).codecs, headerExtensions: [], rtcp: {}, encodings: [{}] }; }
    getContributingSources() { return []; }
    getSynchronizationSources() { return []; }
    getStats() { return this._pc.getStats(); }
  }
  class RTCRtpTransceiver {
    constructor(pc, kind, direction) {
      this._pc = pc; this._kind = kind; this._dir = direction; this.mid = null; this.currentDirection = null; this.stopped = false; this._told = null;
      this.sender = new RTCRtpSender(pc, kind);
      this.receiver = new RTCRtpReceiver(pc, kind, () => this.mid && tell(pc, { do: "key", mid: this.mid }));
    }
    get direction() { return this._dir; }
    set direction(d) { if (d !== this._dir) { this._dir = d; this._pc._needs(); } }
    setCodecPreferences() {}
    stop() { this.stopped = true; this.direction = "inactive"; this._pc._pump(); }
  }

  class RTCSessionDescription {
    constructor(d) { this.type = d.type; this.sdp = d.sdp || ""; }
    toJSON() { return { type: this.type, sdp: this.sdp }; }
  }
  class RTCIceCandidate {
    constructor(c = {}) {
      Object.assign(this, { candidate: c.candidate || "", sdpMid: c.sdpMid ?? null, sdpMLineIndex: c.sdpMLineIndex ?? null, usernameFragment: c.usernameFragment ?? null });
      const p = this.candidate.replace(/^candidate:/, "").split(" ");
      if (p.length > 7) Object.assign(this, { foundation: p[0], component: p[1] === "1" ? "rtp" : "rtcp", protocol: p[2].toLowerCase(), priority: +p[3], address: p[4], port: +p[5], type: p[7] });
    }
    toJSON() { const { candidate, sdpMid, sdpMLineIndex, usernameFragment } = this; return { candidate, sdpMid, sdpMLineIndex, usernameFragment }; }
  }

  class RTCDataChannel extends Heard("open", "message", "close", "closing", "error", "bufferedamountlow") {
    constructor(pc, label, o = {}) {
      super();
      Object.assign(this, { _pc: pc, label, ordered: o.ordered !== false, maxRetransmits: o.maxRetransmits ?? null, maxPacketLifeTime: o.maxPacketLifeTime ?? null,
        protocol: o.protocol || "", negotiated: !!o.negotiated, id: o.id ?? null, readyState: "connecting", binaryType: "arraybuffer", bufferedAmount: 0, bufferedAmountLowThreshold: 0, _ch: null });
    }
    send(what) {
      if (this.readyState !== "open") throw new DOMException("The channel isn't open", "InvalidStateError");
      const go = (bin, buffer) => tell(this._pc, { do: "send", ch: this._ch, bin, data: buffer }, buffer);
      if (typeof what === "string") go(false, new TextEncoder().encode(what).buffer);
      else if (what instanceof Blob) what.arrayBuffer().then((b) => go(true, b));
      else go(true, ArrayBuffer.isView(what) ? what.buffer.slice(what.byteOffset, what.byteOffset + what.byteLength) : what.slice(0));
    }
    _what() { return { label: this.label, protocol: this.protocol, ordered: this.ordered, life: this.maxPacketLifeTime, tries: this.maxRetransmits, id: this.negotiated ? this.id : null }; }
    close() { this._shut(); }
    _shut() { if (this.readyState !== "closed") { this.readyState = "closed"; fire(this, "close"); } }
  }

  // The parts of a description that are the page's to know: each m= with its way and its streams.
  const parts = (sdp) => sdp.split(/\r?\n(?=m=)/).slice(1).map((part) => ({
    kind: part.slice(2).split(" ")[0], off: / 0 /.test(part.split("\n")[0].slice(0, 16)) && part.split(" ")[1] === "0",
    mid: (part.match(/^a=mid:(\S+)/m) || [])[1], dir: (part.match(/^a=(sendrecv|sendonly|recvonly|inactive)/m) || [, "sendrecv"])[1],
    streams: [...part.matchAll(/^a=msid:(\S+)/gm)].map((x) => x[1]).filter((x) => x !== "-"),
  }));
  const sends = (d) => d === "sendrecv" || d === "sendonly", hears = (d) => d === "sendrecv" || d === "recvonly";

  // The servers a page names to find its way out of a home (STUN, TURN), over UDP.
  const servers = (config) => {
    const all = [];
    for (const s of Array.from((config && config.iceServers) || [])) for (const url of [].concat(s.urls || s.url || [])) {
      const m = /^(stun|turn):(\[[\da-f:.]+\]|[^:?]+)(?::(\d+))?(?:\?transport=(\w+))?$/i.exec(url);
      if (!m || (m[4] && m[4].toLowerCase() !== "udp")) continue;
      const turn = m[1].toLowerCase() === "turn";
      all.push({ host: m[2].replace(/[[\]]/g, ""), port: +(m[3] || 3478), ...(turn ? { user: String(s.username || ""), password: String(s.credential || "") } : {}) });
    }
    return all.slice(0, 6);
  };
  const GATHER_MS = 9000; // one that doesn't answer isn't waited for longer

  class RTCPeerConnection extends Heard("track", "icecandidate", "icecandidateerror", "negotiationneeded", "datachannel", "connectionstatechange", "iceconnectionstatechange",
    "icegatheringstatechange", "signalingstatechange", "addstream") {
    constructor(config = {}) {
      super();
      this._id = crypto.randomUUID(); this._config = config; this._lanes = []; this._channels = []; this._streams = new Map(); this._pumps = new Map(); this._offered = false;
      this._s = {}; Object.assign(this._s, { signalingState: "stable", iceConnectionState: "new", iceGatheringState: "new", connectionState: "new", localDescription: null, remoteDescription: null,
        currentLocalDescription: null, currentRemoteDescription: null, pendingLocalDescription: null, pendingRemoteDescription: null, canTrickleIceCandidates: true, sctp: null });
      calls.set(this._id, this);
      const named = servers(config);
      this._ways_out = []; this._looking = named.length > 0; // ways found so far, and whether more may come
      tell(this, { do: "new", servers: named, relay: !!config && config.iceTransportPolicy === "relay" });
      if (this._looking) setTimeout(() => this._gathered(), GATHER_MS);
    }
    static async generateCertificate() { return { expires: Date.now() + 2592e6, getFingerprints: () => [] }; }

    // tracks
    getTransceivers() { return [...this._lanes]; }
    getSenders() { return this._lanes.map((l) => l.sender); }
    getReceivers() { return this._lanes.map((l) => l.receiver); }
    getConfiguration() { return { ...this._config }; }
    setConfiguration(c) { this._config = c; }
    addTransceiver(what, o = {}) {
      const track = typeof what === "string" ? null : what, lane = new RTCRtpTransceiver(this, track ? track.kind : what, o.direction || "sendrecv");
      lane.sender.track = track; lane.sender._streams = o.streams || [];
      this._lanes.push(lane); this._needs();
      return lane;
    }
    addTrack(track, ...streams) {
      if (this.getSenders().some((s) => s.track === track)) throw new DOMException("It is here already", "InvalidAccessError");
      let lane = this._lanes.find((l) => l._kind === track.kind && !l.sender.track && !l.stopped && !l._sent);
      if (!lane) lane = this.addTransceiver(track.kind);
      lane.sender.track = track; lane.sender._streams = streams; lane._sent = true;
      if (!sends(lane._dir)) lane._dir = lane._dir === "recvonly" ? "sendrecv" : "sendonly";
      this._needs(); this._pump();
      return lane.sender;
    }
    addStream(s) { s.getTracks().forEach((t) => this.addTrack(t, s)); }
    removeTrack(sender) {
      const lane = this._lanes.find((l) => l.sender === sender);
      if (!lane) return;
      sender.track = null; lane._dir = lane._dir === "sendrecv" ? "recvonly" : "inactive";
      this._needs(); this._pump();
    }
    createDataChannel(label, o) {
      const c = new RTCDataChannel(this, String(label), o);
      this._channels.push(c);
      if (this._lined) this._line(c); else this._needs();
      return c;
    }

    _line(c) { // on a call that carries text already
      c._asked = true;
      ask(this, { do: "channel", ...c._what() }).then((a) => { c._ch = a.ch; }, () => c._shut());
    }

    // the talk about the call
    _needs() {
      if (this._asking || this.signalingState !== "stable") return;
      this._asking = true;
      queueMicrotask(() => { this._asking = false; if (this.signalingState === "stable") fire(this, "negotiationneeded"); });
    }
    async createOffer(o = {}) {
      for (const k of ["audio", "video"]) if (o[k === "audio" ? "offerToReceiveAudio" : "offerToReceiveVideo"] && !this._lanes.some((l) => l._kind === k)) this.addTransceiver(k, { direction: "recvonly" });
      const fresh = this._lanes.filter((l) => l.mid === null && !l.stopped), rows = this._channels.filter((c) => !c._asked);
      const a = await ask(this, { do: "offer", channels: rows.map((c) => c._what()), change: this._lanes.filter((l) => l.mid !== null).map((l) => ({ mid: l.mid, dir: l._dir })),
        media: fresh.map((l) => ({ kind: l._kind, dir: l._dir, stream: l.sender._streams[0] && l.sender._streams[0].id, track: l.sender.track && l.sender.track.id })) });
      this._drafted = () => { fresh.forEach((l, i) => { l.mid = a.mids[i]; }); rows.forEach((c, i) => { c._asked = true; c._ch = a.chs[i]; }); };
      return { type: "offer", sdp: a.sdp };
    }
    async createAnswer() {
      if (this.signalingState !== "have-remote-offer") throw new DOMException("No offer to answer", "InvalidStateError");
      const a = await ask(this, { do: "accept", sdp: this.remoteDescription.sdp });
      return { type: "answer", sdp: a.sdp };
    }
    async setLocalDescription(d) {
      if (!d || !d.type) d = this.signalingState === "have-remote-offer" ? await this.createAnswer() : await this.createOffer();
      if (d.type === "rollback") return this._signal("stable");
      const s = new RTCSessionDescription(d);
      this._s.localDescription = s;
      if (d.type === "offer") { if (this._drafted) this._drafted(); this._s.pendingLocalDescription = s; this._signal("have-local-offer"); }
      else { this._agree(s, this.remoteDescription); this._ways(parts(s.sdp), false); }
      if (this.iceGatheringState === "new") {
        this._s.iceGatheringState = "gathering"; fire(this, "icegatheringstatechange");
        // Every way known by now is in the description already; said once more for those who send them one by one.
        setTimeout(() => {
          this._telling = true;
          for (const [, c] of this.localDescription.sdp.matchAll(/^a=(candidate:.+?)\r?$/gm)) this._say_way(c);
          this._ways_out.forEach((c) => this._way(c));
          if (!this._looking) this._gathered();
        });
      } else this._ways_out.forEach((c) => this._write_way(c));
    }
    _first() { return (parts(this.localDescription.sdp)[0] || {}).mid ?? null; }
    _say_way(c) { fire(this, "icecandidate", { candidate: new RTCIceCandidate({ candidate: c, sdpMid: this._first(), sdpMLineIndex: 0 }) }); }
    _write_way(c) { // into the description, for those who send it whole
      const d = this.localDescription;
      if (!d || d.sdp.includes(c.split(" ufrag ")[0])) return false;
      const at = d.sdp.indexOf("\r\na=mid:");
      if (at < 0) return false;
      const s = new RTCSessionDescription({ type: d.type, sdp: d.sdp.slice(0, at) + "\r\na=" + c.split(" ufrag ")[0] + d.sdp.slice(at) });
      for (const k of ["localDescription", "currentLocalDescription", "pendingLocalDescription"]) if (this._s[k] === d) this._s[k] = s;
      return true;
    }
    _way(c) { if (this._write_way(c)) this._say_way(c); }
    _gathered() {
      this._looking = false;
      if (!this._telling || this.iceGatheringState === "complete" || this.signalingState === "closed") return;
      this._s.iceGatheringState = "complete"; fire(this, "icegatheringstatechange"); fire(this, "icecandidate", { candidate: null });
    }
    async setRemoteDescription(d) {
      const s = new RTCSessionDescription(d), p = parts(s.sdp);
      if (d.type === "offer") {
        this._s.remoteDescription = this._s.pendingRemoteDescription = s; this._signal("have-remote-offer");
        for (const m of p.filter((m) => m.kind !== "application" && !this._lanes.some((l) => l.mid === m.mid))) {
          let lane = this._lanes.find((l) => l.mid === null && l._kind === m.kind);
          if (!lane) { lane = new RTCRtpTransceiver(this, m.kind, "recvonly"); this._lanes.push(lane); }
          lane.mid = m.mid;
        }
        this._arrive(p);
      } else {
        await ask(this, { do: "answered", sdp: s.sdp });
        this._s.remoteDescription = s;
        this._agree(this.localDescription, s); this._ways(p, true); this._arrive(p);
      }
    }
    _agree(here, there) {
      this._s.currentLocalDescription = this._s.localDescription = here; this._s.currentRemoteDescription = this._s.remoteDescription = there;
      this._s.pendingLocalDescription = this._s.pendingRemoteDescription = null; this._signal("stable");
      if (/^m=application [1-9]/m.test(here.sdp)) { this._lined = true; this._channels.filter((c) => !c._asked).forEach((c) => this._line(c)); }
      if (this.iceConnectionState === "new") this._ice("checking");
      if (this._lanes.some((l) => l.mid === null && !l.stopped)) this._needs();
    }
    _ways(p, theirs) { // which way each part goes now
      const turned = { sendonly: "recvonly", recvonly: "sendonly" };
      for (const m of p) { const l = this._lanes.find((x) => x.mid === m.mid); if (l) l.currentDirection = theirs ? turned[m.dir] || m.dir : m.dir; }
      this._pump();
    }
    _arrive(p) {
      for (const m of p) {
        const lane = this._lanes.find((l) => l.mid === m.mid);
        if (!lane || lane._told || !sends(m.dir)) continue;
        lane._told = true;
        const streams = m.streams.map((id) => {
          if (!this._streams.has(id)) { const s = new MediaStream(); Object.defineProperty(s, "id", { value: id }); this._streams.set(id, s); fire(this, "addstream", { stream: s }); }
          return this._streams.get(id);
        });
        streams.forEach((s) => s.addTrack(lane.receiver.track));
        fire(this, "track", { track: lane.receiver.track, receiver: lane.receiver, transceiver: lane, streams });
      }
    }
    async addIceCandidate(c) { if (c && c.candidate) tell(this, { do: "candidate", c: c.candidate.replace(/^a=/, "") }); }
    restartIce() { this._needs(); }

    // the call itself
    _signal(s) { if (this.signalingState !== s && this.signalingState !== "closed") { this._s.signalingState = s; fire(this, "signalingstatechange"); } }
    _ice(s) {
      if (this.iceConnectionState === s || this.iceConnectionState === "closed") return;
      this._s.iceConnectionState = s; fire(this, "iceconnectionstatechange");
      const all = { checking: "connecting", disconnected: "disconnected", failed: "failed" }[s];
      if (all) this._whole(all);
      else if ((s === "connected" || s === "completed") && this._secure) this._whole("connected");
    }
    _whole(s) { if (this.connectionState !== s && this.connectionState !== "closed") { this._s.connectionState = s; fire(this, "connectionstatechange"); this._pump(); } }
    _pump() { // each of ours that goes out, and no other
      for (const lane of this._lanes) {
        const t = lane.sender.track, active = lane.sender._set.encodings.some((e) => e.active !== false);
        const on = t && active && !lane.stopped && lane.mid !== null && this.connectionState === "connected" && sends(lane.currentDirection || lane._dir), was = this._pumps.get(lane);
        if (was && (!on || was.track !== t)) { was.stop(); this._pumps.delete(lane); }
        if (on && !this._pumps.has(lane)) {
          const out = (data, at) => { this._sent += data.byteLength; tell(this, { do: "frame", mid: lane.mid, t: at, data }, data); };
          this._pumps.set(lane, t.kind === "audio" ? new Recorder(t, out) : new Filmer(t, out));
        }
      }
    }
    _heard(m) {
      const lane = m.mid && this._lanes.find((l) => l.mid === m.mid);
      if (m.is === "frame") { this._got += m.data.byteLength; if (lane && hears(lane.currentDirection || "sendrecv")) lane.receiver._end.take(m); }
      else if (m.is === "key") { const p = lane && this._pumps.get(lane); if (p) p.whole = true; }
      else if (m.is === "candidate") { this._ways_out.push(m.c); if (this._telling) this._way(m.c); }
      else if (m.is === "gathered") this._gathered();
      else if (m.is === "ice") this._ice({ new: "new", checking: "checking", connected: "connected", completed: "completed" }[m.state] || "disconnected");
      else if (m.is === "connected") { this._secure = true; this._whole("connected"); }
      else if (m.is === "open") {
        let c = this._channels.find((x) => x._ch === m.ch || (x._asked && !x._ch && x.label === m.label));
        const theirs = !c;
        if (theirs) { c = new RTCDataChannel(this, m.label); this._channels.push(c); }
        c._ch = m.ch; c.readyState = "open";
        if (theirs) fire(this, "datachannel", { channel: c });
        fire(c, "open");
      } else if (m.is === "data") {
        const c = this._channels.find((x) => x._ch === m.ch);
        if (c) c.dispatchEvent(new MessageEvent("message", { data: !m.bin ? new TextDecoder().decode(m.data) : c.binaryType === "blob" ? new Blob([m.data]) : m.data }));
      } else if (m.is === "shut") { const c = this._channels.find((x) => x._ch === m.ch); if (c) c._shut(); }
      else if (m.is === "fault" || m.is === "closed") this._ice("failed");
    }
    _sent = 0; _got = 0;
    async getStats() {
      const at = performance.timeOrigin + performance.now(), all = new Map([["transport", { id: "transport", type: "transport", timestamp: at, bytesSent: this._sent, bytesReceived: this._got }]]);
      for (const l of this._lanes) all.set("in" + l.mid, { id: "in" + l.mid, type: "inbound-rtp", kind: l._kind, mid: l.mid, timestamp: at, framesDecoded: l.receiver._end.frames });
      return all;
    }
    close() {
      if (this.signalingState === "closed") return;
      tell(this, { do: "close" });
      this._s.signalingState = this._s.connectionState = this._s.iceConnectionState = "closed";
      for (const p of this._pumps.values()) p.stop();
      this._pumps.clear();
      for (const l of this._lanes) { l.stopped = true; l.receiver._end.stop(); }
      this._channels.forEach((c) => c._shut());
      calls.delete(this._id);
    }
  }

  // States are read on the prototype and written by nobody else, as in an engine
  // that has calls: sites' own additions look for them there.
  const readable = (C, ...names) => names.forEach((name) => Object.defineProperty(C.prototype, name, {
    configurable: true, enumerable: true, get() { return this._s[name]; } }));
  readable(RTCPeerConnection, "signalingState", "iceConnectionState", "iceGatheringState", "connectionState", "localDescription", "remoteDescription", "currentLocalDescription", "currentRemoteDescription", "pendingLocalDescription", "pendingRemoteDescription", "canTrickleIceCandidates", "sctp");

  const TrackEvent = class RTCTrackEvent extends Event { constructor(t, o) { super(t, o); Object.assign(this, o); } };
  const IceEvent = class RTCPeerConnectionIceEvent extends Event { constructor(t, o = {}) { super(t, o); this.candidate = o.candidate ?? null; } };
  const ChannelEvent = class RTCDataChannelEvent extends Event { constructor(t, o) { super(t, o); this.channel = o.channel; } };
  const all = { RTCPeerConnection, RTCSessionDescription, RTCIceCandidate, RTCRtpSender, RTCRtpReceiver, RTCRtpTransceiver, RTCDataChannel, RTCTrackEvent: TrackEvent,
    RTCPeerConnectionIceEvent: IceEvent, RTCDataChannelEvent: ChannelEvent };
  for (const [name, value] of Object.entries(all)) Object.defineProperty(window, name, { value, configurable: true, writable: true });
})();
