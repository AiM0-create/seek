// While the camera is switched off (Settings, Privacy), WebKit answers a page
// that no camera exists, and nobody is told why. This tells page.js, which
// tells Seek; the page gets the answer it always got.
(function () {
  'use strict';
  const D = window.MediaDevices && MediaDevices.prototype, real = D && D.getUserMedia;
  if (!real) return;
  const apply = Reflect.apply, send = EventTarget.prototype.dispatchEvent, Made = Event;
  D.getUserMedia = function getUserMedia(what) {
    if (what && what.video) try { apply(send, document, [new Made("seek-camera-off")]); } catch (e) {}
    return apply(real, this, arguments);
  };
})();
