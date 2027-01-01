//! The network side of a video call, for Seek. WebKitGTK as distributions
//! build it has none, but it can code and decode pictures and sound itself:
//! the page does that, and this finds the other side, agrees on keys with it
//! and carries the frames (str0m: ICE, DTLS, SRTP, SCTP).
//!
//! One JSON object a line, both ways; bytes in base64 under "d". Each names
//! its call ("pc"); a question carries "n", and its answer the same.

mod b64;
mod md5;
mod servers;
mod shut;

use serde_json::{json, Value};
use std::collections::{HashMap, VecDeque};
use std::io::{BufRead, Write};
use std::net::{IpAddr, SocketAddr, UdpSocket};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::time::{Duration, Instant};

use str0m::change::{SdpAnswer, SdpOffer, SdpPendingOffer};
use str0m::channel::{ChannelConfig, ChannelId, Reliability};
use str0m::media::{Direction, KeyframeRequestKind, MediaKind, MediaTime, Mid};
use str0m::net::{Protocol, Receive};
use str0m::{Candidate, Event, IceConnectionState, Input, Output, Rtc};

use servers::{Heard, Login, Servers, Way};

const MOST_CALLS: usize = 64;

fn say(v: Value) {
    let mut out = std::io::stdout().lock();
    if writeln!(out, "{v}").and_then(|_| out.flush()).is_err() {
        std::process::exit(0); // Seek has gone
    }
}

/// The address this computer reaches others from. Nothing is sent.
fn own_address() -> IpAddr {
    let find = || -> std::io::Result<IpAddr> {
        let s = UdpSocket::bind("0.0.0.0:0")?;
        s.connect("192.0.2.1:9")?;
        Ok(s.local_addr()?.ip())
    };
    find().unwrap_or(IpAddr::from([127, 0, 0, 1]))
}

struct Call {
    id: String,
    rtc: Rtc,
    socket: UdpSocket,
    here: SocketAddr,
    waker: SocketAddr,
    offered: Option<SdpPendingOffer>,
    channels: HashMap<String, ChannelId>,
    unsent: VecDeque<(ChannelId, bool, Vec<u8>)>, // for a line that was full
    began: Instant,
    servers: Servers,
    only_relay: bool,
}

fn text<'a>(v: &'a Value, key: &str) -> &'a str {
    v[key].as_str().unwrap_or("")
}

fn direction(s: &str) -> Direction {
    match s {
        "sendonly" => Direction::SendOnly,
        "recvonly" => Direction::RecvOnly,
        "inactive" => Direction::Inactive,
        _ => Direction::SendRecv,
    }
}

fn line(v: &Value) -> ChannelConfig {
    let number = |k: &str| v[k].as_u64().map(|n| n.min(u16::MAX as u64) as u16);
    ChannelConfig {
        label: text(v, "label").to_owned(),
        protocol: text(v, "protocol").to_owned(),
        ordered: v["ordered"].as_bool().unwrap_or(true),
        reliability: match (number("life"), number("tries")) {
            (Some(lifetime), _) => Reliability::MaxPacketLifetime { lifetime },
            (_, Some(retransmits)) => Reliability::MaxRetransmits { retransmits },
            _ => Reliability::Reliable,
        },
        negotiated: number("id"),
    }
}

impl Call {
    fn new(id: String, waker: SocketAddr, only_relay: bool) -> std::io::Result<Call> {
        let socket = UdpSocket::bind(SocketAddr::new(own_address(), 0))?;
        let here = socket.local_addr()?;
        // What the engine can both make and show (WebCodecs, probed Dec 2026).
        let mut rtc = Rtc::builder().clear_codecs().enable_opus(true, false).enable_vp8(true).build(Instant::now());
        if let (false, Ok(c)) = (only_relay, Candidate::host(here, "udp")) {
            rtc.add_local_candidate(c);
        }
        Ok(Call { id, rtc, socket, here, waker, offered: None, channels: HashMap::new(), unsent: VecDeque::new(), began: Instant::now(), servers: Servers::default(), only_relay })
    }

    /// One wish of the page's. An answer to its question, or what went wrong.
    fn wish(&mut self, v: &Value) -> Result<Option<Value>, String> {
        let e = |e: &dyn std::fmt::Display| e.to_string();
        match text(v, "do") {
            "offer" => {
                let mut api = self.rtc.sdp_api();
                let mut mids = vec![];
                for m in v["media"].as_array().into_iter().flatten() {
                    let kind = if text(m, "kind") == "audio" { MediaKind::Audio } else { MediaKind::Video };
                    let part = |k: &str| m[k].as_str().map(str::to_owned);
                    mids.push(api.add_media(kind, direction(text(m, "dir")), part("stream"), part("track"), None).to_string());
                }
                for m in v["change"].as_array().into_iter().flatten() {
                    api.set_direction(Mid::from(text(m, "mid")), direction(text(m, "dir")));
                }
                let mut lines = vec![];
                for c in v["channels"].as_array().into_iter().flatten() {
                    let id = api.add_channel_with_config(line(c));
                    lines.push(format!("{id:?}"));
                    self.channels.insert(format!("{id:?}"), id);
                }
                let Some((offer, pending)) = api.apply() else { return Err("nothing to offer".into()) };
                self.offered = Some(pending);
                Ok(Some(json!({"sdp": offer.to_sdp_string(), "mids": mids, "chs": lines})))
            }
            "channel" => {
                // One more line in a call that has some: nothing to agree on again.
                let id = self.rtc.direct_api().create_data_channel(line(v));
                self.channels.insert(format!("{id:?}"), id);
                Ok(Some(json!({"ch": format!("{id:?}")})))
            }
            "accept" => {
                // Either role was offered: ours is to begin. str0m would wait instead, and a
                // meeting's server (Jitsi's) waits too, so its text line never opened.
                let theirs = text(v, "sdp").replace("a=setup:actpass", "a=setup:passive");
                let offer = SdpOffer::from_sdp_string(&theirs).map_err(|x| e(&x))?;
                let answer = self.rtc.sdp_api().accept_offer(offer).map_err(|x| e(&x))?;
                Ok(Some(json!({"sdp": answer.to_sdp_string()})))
            }
            "answered" => {
                let answer = SdpAnswer::from_sdp_string(text(v, "sdp")).map_err(|x| e(&x))?;
                let pending = self.offered.take().ok_or("no offer is out")?;
                self.rtc.sdp_api().accept_answer(pending, answer).map_err(|x| e(&x))?;
                Ok(Some(json!({})))
            }
            "servers" => {
                for s in v["list"].as_array().into_iter().flatten() {
                    let Ok(at) = text(s, "at").parse::<SocketAddr>() else { continue };
                    let login = s["user"].as_str().map(|user| Login { user: user.into(), password: text(s, "password").into() });
                    if at.is_ipv4() == self.here.is_ipv4() {
                        self.servers.add(at, login, Instant::now());
                    }
                }
                self.servers.named |= v["all"] == true;
                self.ask_servers();
                Ok(None)
            }
            "candidate" => {
                // One that can't be read (a .local name, TCP) is one way fewer, no fault.
                if let Ok(c) = Candidate::from_sdp_string(text(v, "c")) {
                    self.rtc.add_remote_candidate(c);
                }
                Ok(None)
            }
            "frame" => {
                let mid = Mid::from(text(v, "mid"));
                let Some(kind) = self.rtc.media(mid).map(|m| m.kind()) else { return Ok(None) };
                let Some(data) = b64::decode(text(v, "d")) else { return Ok(None) };
                let at = v["t"].as_u64().unwrap_or(0); // microseconds, as WebCodecs counts
                let time = match kind {
                    MediaKind::Audio => MediaTime::from_micros(at).rebase(str0m::media::Frequency::FORTY_EIGHT_KHZ),
                    MediaKind::Video => MediaTime::from_micros(at).rebase(str0m::media::Frequency::NINETY_KHZ),
                };
                if let Some(w) = self.rtc.writer(mid) {
                    let pt = w.payload_params().next().map(|p| p.pt());
                    if let Some(pt) = pt {
                        w.write(pt, Instant::now(), time, data).map_err(|x| e(&x))?;
                    }
                }
                Ok(None)
            }
            "key" => {
                if let Some(mut w) = self.rtc.writer(Mid::from(text(v, "mid"))) {
                    let _ = w.request_keyframe(None, KeyframeRequestKind::Pli);
                }
                Ok(None)
            }
            "send" => {
                let id = self.channels.get(text(v, "ch")).copied();
                let binary = v["bin"].as_bool().unwrap_or(false);
                if let (Some(id), Some(data)) = (id, b64::decode(text(v, "d"))) {
                    self.unsent.push_back((id, binary, data));
                    self.send_on()?;
                }
                Ok(None)
            }
            other => Err(format!("no such wish: {other}")),
        }
    }

    fn send_on(&mut self) -> Result<(), String> {
        while let Some((id, binary, data)) = self.unsent.front() {
            match self.rtc.channel(*id) {
                Some(mut c) => {
                    if !c.write(*binary, data).map_err(|e| e.to_string())? {
                        break;
                    }
                }
                None if self.channels.values().any(|c| c == id) => break, // not open yet
                None => {}
            }
            self.unsent.pop_front();
            if self.drain().is_none() {
                break;
            }
        }
        Ok(())
    }

    /// What the servers are due, and when they are next.
    fn ask_servers(&mut self) -> Option<Instant> {
        let (parcels, next) = self.servers.due(Instant::now());
        for (to, data) in parcels {
            let _ = self.socket.send_to(&data, to);
        }
        if self.servers.done() {
            say(json!({"pc": self.id, "is": "gathered"}));
        }
        next
    }

    fn found(&mut self, way: Way) {
        let candidate = match way {
            Way::Outside(_) if self.only_relay => return,
            Way::Outside(at) => Candidate::server_reflexive(at, self.here, "udp"),
            Way::Relay(at) => Candidate::relayed(at, self.here, "udp"),
        };
        if let Some(c) = candidate.ok().and_then(|c| self.rtc.add_local_candidate(c)) {
            say(json!({"pc": self.id, "is": "candidate", "c": c.to_sdp_string()}));
        }
    }

    fn heard(&mut self, event: Event) -> bool {
        let pc = &self.id;
        match event {
            Event::Connected => say(json!({"pc": pc, "is": "connected"})),
            Event::IceConnectionStateChange(s) => {
                say(json!({"pc": pc, "is": "ice", "state": format!("{s:?}").to_lowercase()}));
                if s == IceConnectionState::Disconnected && self.began.elapsed() > Duration::from_secs(1) {
                    return true; // the page may still offer another way in
                }
            }
            Event::MediaData(d) => {
                let kind = if d.params.spec().codec.is_audio() { "audio" } else { "video" };
                say(json!({"pc": pc, "is": "frame", "mid": d.mid.to_string(), "kind": kind, "whole": d.contiguous,
                           "t": d.time.as_micros(), "d": b64::encode(&d.data)}));
            }
            Event::KeyframeRequest(k) => say(json!({"pc": pc, "is": "key", "mid": k.mid.to_string()})),
            Event::ChannelOpen(id, label) => {
                self.channels.insert(format!("{id:?}"), id);
                say(json!({"pc": pc, "is": "open", "ch": format!("{id:?}"), "label": label}));
            }
            Event::ChannelData(d) => {
                say(json!({"pc": pc, "is": "data", "ch": format!("{:?}", d.id), "bin": d.binary, "d": b64::encode(&d.data)}))
            }
            Event::ChannelClose(id) => {
                self.channels.remove(&format!("{id:?}"));
                say(json!({"pc": pc, "is": "shut", "ch": format!("{id:?}")}))
            }
            Event::Closed => return false,
            _ => {}
        }
        true
    }

    fn drain(&mut self) -> Option<Instant> {
        loop {
            match self.rtc.poll_output() {
                Ok(Output::Timeout(t)) => return self.rtc.is_alive().then_some(t),
                Ok(Output::Transmit(t)) => {
                    if t.source == self.here {
                        let _ = self.socket.send_to(&t.contents, t.destination);
                    } else if let Some((to, data)) = self.servers.carry(t.source, t.destination, &t.contents, Instant::now()) {
                        self.ask_servers(); // the leave to send there goes first
                        let _ = self.socket.send_to(&data, to);
                    }
                }
                Ok(Output::Event(e)) => {
                    if !self.heard(e) {
                        return None;
                    }
                }
                Err(e) => {
                    say(json!({"pc": self.id, "is": "fault", "why": e.to_string()}));
                    return None;
                }
            }
        }
    }

    fn run(mut self, wishes: Receiver<Value>) {
        let mut buf = vec![0u8; 2000];
        'call: while let Some(mut next) = self.drain() {
            loop {
                match wishes.try_recv() {
                    Ok(v) => {
                        if text(&v, "do") == "close" {
                            let _ = self.rtc.close();
                            self.drain();
                            for (to, data) in self.servers.end(Instant::now()) {
                                let _ = self.socket.send_to(&data, to);
                            }
                            break 'call;
                        }
                        let told = self.wish(&v);
                        if v["n"].is_u64() || told.is_err() {
                            let mut a = match told {
                                Ok(a) => a.unwrap_or(json!({})),
                                Err(why) => json!({"why": why}),
                            };
                            a["pc"] = json!(self.id);
                            a["n"] = v["n"].clone();
                            a["is"] = json!("answer");
                            say(a);
                        }
                        match self.drain() {
                            Some(t) => next = t,
                            None => break 'call,
                        }
                    }
                    Err(std::sync::mpsc::TryRecvError::Empty) => break,
                    Err(_) => break 'call,
                }
            }
            if let Some(at) = self.ask_servers() {
                next = next.min(at);
            }
            let wait = next.saturating_duration_since(Instant::now()).clamp(Duration::from_millis(1), Duration::from_secs(5));
            let _ = self.socket.set_read_timeout(Some(wait));
            let now;
            let mut carried = vec![];
            let input = match self.socket.recv_from(&mut buf) {
                Ok((_, from)) if from == self.waker => continue, // a wish came
                Ok((n, source)) => {
                    now = Instant::now();
                    let (source, destination) = match self.servers.heard(source, &buf[..n], now) {
                        Heard::Other => (source, self.here),
                        Heard::Nothing => continue,
                        Heard::Ways(ways) => {
                            ways.into_iter().for_each(|way| self.found(way));
                            self.ask_servers();
                            continue;
                        }
                        Heard::Carried { from, to, data } => {
                            carried = data;
                            (from, to)
                        }
                    };
                    let Ok(contents) = (if destination == self.here { &buf[..n] } else { &carried[..] }).try_into() else { continue };
                    Input::Receive(now, Receive { proto: Protocol::Udp, source, destination, contents })
                }
                Err(_) => Input::Timeout(Instant::now()),
            };
            if let Err(e) = self.rtc.handle_input(input) {
                say(json!({"pc": self.id, "is": "fault", "why": e.to_string()}));
                break;
            }
            if !self.unsent.is_empty() && self.drain().is_some() {
                let _ = self.send_on();
            }
        }
        say(json!({"pc": self.id, "is": "closed"}));
    }
}

fn main() -> std::io::Result<()> {
    shut::shut()?;
    let waker = UdpSocket::bind(SocketAddr::new(own_address(), 0))?;
    let from = waker.local_addr()?;
    let mut calls: HashMap<String, (Sender<Value>, SocketAddr)> = HashMap::new();
    for line in std::io::stdin().lock().lines() {
        let Ok(v) = serde_json::from_str::<Value>(&line?) else { continue };
        let id = text(&v, "pc").to_owned();
        if text(&v, "do") == "new" {
            if calls.len() >= MOST_CALLS || calls.contains_key(&id) {
                say(json!({"pc": id, "is": "fault", "why": "too many calls"}));
                continue;
            }
            match Call::new(id.clone(), from, v["relay"] == true) {
                Ok(call) => {
                    let (tx, rx) = channel();
                    calls.insert(id, (tx, call.here));
                    std::thread::spawn(move || call.run(rx));
                }
                Err(e) => say(json!({"pc": id, "is": "fault", "why": e.to_string()})),
            }
            continue;
        }
        let last = text(&v, "do") == "close";
        if let Some((tx, at)) = calls.get(&id) {
            let _ = tx.send(v);
            let _ = waker.send_to(&[0], at);
        }
        if last {
            calls.remove(&id);
        }
    }
    Ok(())
}
