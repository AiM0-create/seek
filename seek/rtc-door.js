// In Seek's own world: between a page's rtc.js and Seek (calling.py). What
// comes back is fetched by a question that Seek answers once there is
// something, so it works in frames too and stops with the page.
(function () {
  'use strict';
  const page = crypto.randomUUID(), seek = webkit.messageHandlers.calling, SOME = 0x8000;
  const pack = (buffer) => {
    const b = new Uint8Array(buffer);
    let s = "";
    for (let i = 0; i < b.length; i += SOME) s += String.fromCharCode.apply(null, b.subarray(i, i + SOME));
    return btoa(s);
  };
  const unpack = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer;
  // This computer's address at home is for a page that may use the camera or
  // microphone, no other. Devices have names only then, and a page can't say
  // otherwise in this world.
  const trusted = async () => {
    try { return (await navigator.mediaDevices.enumerateDevices()).some((d) => d.label); } catch (e) { return false; }
  };
  document.addEventListener("seek-call-door", ({ ports: [port] }) => {
    let listening = false;
    const listen = async () => {
      listening = true;
      for (;;) {
        let news;
        try { news = JSON.parse(await seek.postMessage(JSON.stringify({ page, hear: true }))); } catch (e) { break; }
        if (!news) break; // no call of this page's is left
        for (const m of news) {
          if (m.sdp && !(await trusted())) m.sdp = m.sdp.replace(/^a=candidate:.*\r?\n/gm, "");
          if (m.is === "candidate" && !(await trusted())) continue;
          const data = "d" in m ? unpack(m.d) : null;
          delete m.d;
          if (data) port.postMessage({ ...m, data }, [data]);
          else port.postMessage(m);
        }
      }
      listening = false;
    };
    const send = (rest) => seek.postMessage(JSON.stringify({ page, tell: rest })).then(() => { if (!listening) listen(); }, () => {});
    let held = null; // while a new call waits, what follows it waits too
    port.onmessage = ({ data: m }) => {
      const { data, ...rest } = m;
      if (data) rest.d = pack(data);
      if (rest.do === "new" && rest.servers && rest.servers.length) {
        // Nor does any other page have Seek ask its servers.
        const mine = (held || Promise.resolve()).then(trusted).then((yes) => {
          if (!yes) rest.servers = [];
          send(rest);
          if (held === mine) held = null;
        });
        held = mine;
      } else if (held) held.then(() => send(rest));
      else send(rest);
    };
    addEventListener("pagehide", () => seek.postMessage(JSON.stringify({ page, bye: true })).catch(() => {}));
  }, { once: true });
  document.dispatchEvent(new Event("seek-call-ready"));
})();
