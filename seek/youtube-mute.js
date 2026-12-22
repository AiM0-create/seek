// From the macOS browser Search (YouTubeAds.swift).
// MIT License, Copyright (c) 2026 Office Commun.
// In Seek's world: an ad that plays all the same is muted, at its own speed.
// Never sped up or skipped: YouTube times it, and a short one means a blocker.
(function () {
  'use strict';
  if (["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"].indexOf(location.hostname) < 0) return;
  var held = new WeakMap();
  function look(event) {
    var video = event.target;
    if (!(video instanceof HTMLVideoElement)) return;
    var player = video.closest('.html5-video-player');
    var ad = !!player && player.classList.contains('ad-showing');
    var was = held.get(video);
    try {
      if (ad) {
        if (!was) {
          held.set(video, { muted: video.muted });
          video.muted = true;
        }
      } else if (was) {
        held.delete(video);
        video.muted = was.muted;
      }
    } catch (e) {}
  }
  ['playing', 'timeupdate', 'durationchange', 'emptied'].forEach(function (type) {
    document.addEventListener(type, look, true);
  });
})();
