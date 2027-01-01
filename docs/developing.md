# Working on Seek

## Where things are kept

| What | Where |
|---|---|
| Settings | `~/.config/seek/settings.json` |
| Session, history, cookies, hidden elements, filter lists | `~/.local/share/seek/` |
| Web cache, site icons | `~/.cache/seek/` |

`settings.json` also holds:

- `search_engine`: `brave`, `duckduckgo`, `google`, `startpage`, `kagi`, or any
  address with `{}` where the words go
- `sidebar_side`: `left`, `right`, `top` or `bottom`
- `sleep_after_minutes` (0 = never)
- `pages_recent_mb` (0 = no early sleep)
- `adblock_refresh_days`
- `block_third_party_cookies`
- `restore_session`

Set `SEEK_PROFILE=/some/folder` to keep everything there instead. The tests use
this, so they never touch your real browser.

## Running it from here

`./seek-browser` runs Seek from this folder, once `install.sh` has built it. While
working on it, `cd rust && cargo build --release` is enough.

## How it's built

| Folder | What is in it |
|---|---|
| `rust/core` | What needs no window: addresses, history, the session, settings, folders, sync, names |
| `rust/app` | The browser. Each file says at its top what it does |
| `rust/calls` | The network side of video calls: a program of its own, with no way to files, other programs or anything but UDP |
| `seek/*.js` | The scripts that run in pages, most in a world of their own the page can't see |
| `seek/*.css` | The look |
| `page-helper` | Loaded into each page's process: weighs it, runs the lists' scripts before the page's own, and hides what they hide everywhere |
| `adblock-compiler` | Turns filter lists into WebKit's rules with Brave's `adblock` crate |

## Tests

```bash
(cd rust && cargo test && cargo build --release --features drive --target-dir target/drive)
python3 tests/rust_drive.py            # every phase, or name some
```

They drive a real Seek on a screen of its own (`gtk4-broadwayd`), with throwaway
profiles, so nothing opens on yours. The way in they use is only in a build with
`--features drive`, never in what people run. `tests/call_helper.py` puts two call
helpers in a call with each other.

`tests/rust_parity.py` asks this Seek and the Python one the same questions, and
`tests/rust_compare.py` measures them side by side. Both, and the phase `sync`, need
the Python one: `git worktree add ../linux-python python`.

## Publishing a version

`./release.sh key`, once, makes the key releases are signed with. It stays in
`~/.config/seek-release`, under your passphrase; its public half goes in
`data/update-key.txt` and has to be committed. Then, for each version: raise it in
`rust/app/Cargo.toml`, name its part of CHANGELOG.md `## 0.4.1`, push `main`, and run
`./release.sh`. `./release.sh try` does all but publish.

Seek asks `releases/latest/download/seek-update.json` and its signature, and takes a
newer version only if the two fit its key and the package fits the sum in there. It is
unpacked in `updates/<version>` beside its data and has to say its version before it
counts. The installed Seek always starts first and hands over to the newest that works;
one that ends before its window was there is marked `bad` and not used again.

## Limits

- WebKitGTK has no picture-in-picture. The floating window asks to stay on
  top, but GNOME on Wayland only honours that if you right-click its title
  bar and choose *Always on Top*.
- Of the lists' scriptlets (the uBlock `##+js(...)` rules), Seek runs the 24
  commonest kinds. It leaves out the rarer ones, those of the cookie lists
  (some press "accept" for you) and rules whose site is written as a pattern.
- Saved passwords aren't filled inside a frame from
  another site.
