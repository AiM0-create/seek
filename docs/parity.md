# Rust and Python, side by side

Seek was written in Python until 1 January 2027. The Rust one took its place then, with
every part of it as of `8368534`; the Python one is kept on the branch `python`.

## Where things are

- `rust/core`: what needs no window. Most modules have the name of the Python file.
- `rust/app`: the browser. `rust/calls`: the network side of video calls, a program of its
  own with no way to files, other programs or anything but UDP.
- `seek/*.js`, `*.css`, `data/`: the same files for both. `adblock-compiler` and
  `page-helper` were Rust already.

## How it is checked

- `tests/rust_parity.py` asks both the same questions, ordinary and nonsense (some
  200,000 a run): addresses, history, sessions, settings, names, folders and the rest of
  `rust/core`.
- `tests/rust_drive.py PHASE…` drives the whole browser on a screen of its own, built with
  `--features drive` into `rust/target/drive`: that way in is never in what people run.
  Its phases are those the Python one had, and `calls`, `links` and `settings`.
- `tests/call_helper.py`: two call helpers in a call with each other.
- `tests/rust_compare.py`: start, memory and processor time beside the Python one.

## Not checked by any of these

- On a real desktop: frame timing, the graphics driver chosen at the start, full screen,
  Ubuntu's dock, keeping the screen awake, a real mouse's side buttons.
- A real keyring, camera, microphone and shared screen; a call with a real site.
- Printing, the web inspector, a YouTube watch page (it crashes WebKitGTK on the tests'
  screen, whichever Seek).

## Different from Python, on purpose

- Video calls work in Seek itself. A Meet, Zoom, Teams, Webex, Jitsi or Whereby link is
  still offered to the computer's other browser, as none of them has been tried whole.
  Missing from calls: a direct line between two homes (STUN and TURN), simulcast, H.264.
