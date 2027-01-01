// In the page's own world, as its player and its mediaSession are only there: what
// plays, in the page's words, and whether it is something to listen to (a song, a
// podcast) or to watch. Only read, and only when the small window asks.
(() => {
  const text = (s) => typeof s === "string" ? s.trim().slice(0, 300) : "";
  const said = { title: "", by: "", art: "", listen: false };
  const LISTEN = /(^|\.)(music\.youtube|open\.spotify|soundcloud|bandcamp|deezer|tidal|music\.apple|podcasts\.apple|gaana|jiosaavn|wynk|mixcloud|audiomack|pocketcasts|overcast)\.[a-z]+$/;
  try {
    const now = navigator.mediaSession && navigator.mediaSession.metadata;
    if (now) {
      const art = [...(now.artwork || [])].sort((a, b) => parseInt(b.sizes) - parseInt(a.sizes))[0];
      Object.assign(said, { title: text(now.title), by: text(now.artist), art: text(art && art.src) });
    }
  } catch (e) {}
  try {
    said.listen = LISTEN.test(location.hostname);
    const player = document.getElementById("movie_player") || document.getElementById("shorts-player");
    const data = player && typeof player.getPlayerResponse === "function" && player.getPlayerResponse();
    if (data && data.videoDetails) {
      const d = data.videoDetails, more = (data.microformat && data.microformat.playerMicroformatRenderer) || {};
      const words = [d.title, d.author, ...(d.keywords || [])].join("\n");
      said.title = text(d.title) || said.title;
      said.by = text(d.author).replace(/ - Topic$/, "") || said.by;
      if (/^[\w-]{11}$/.test(d.videoId)) said.art = `https://i.ytimg.com/vi/${d.videoId}/mqdefault.jpg`;
      said.listen = said.listen || !!d.musicVideoType || more.category === "Music" || /\bpodcasts?\b/i.test(words);
    } else if (!said.listen) {
      // A page with sound and no picture that moves.
      const on = (m) => m.readyState > 0 && (!m.paused || m.currentTime > 0);
      said.listen = [...document.querySelectorAll("audio")].some(on) && ![...document.querySelectorAll("video")].some((v) => on(v) && v.clientWidth >= 200);
    }
  } catch (e) {}
  said.title = said.title || text(document.title);
  said.by = said.by || location.hostname.replace(/^www\./, "");
  return JSON.stringify(said);
})()
