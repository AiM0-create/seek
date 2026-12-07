# Search teardown 6: extensions, AI, agent control, dev tools, bench, build

This was read from Search's source (a clone of its repository); nothing was run. The "→ Linux" notes say how each part would carry over to Seek (Python + GTK 4 + WebKitGTK 6).

## Size and shape

- **Line counts:**
  - `Sources/Search`: 158k lines in 268 files.
  - `DevToolsFull`: 71k lines in 158 files.
  - `DevToolsShared`: 4k lines.
  - `SearchPluginAPI`: 119 lines.
- **No third-party dependencies.** `Package.swift` has none; the app uses Apple frameworks only.
  - llama.cpp lives in the separately downloaded AI engine.
  - dmgbuild is used at build time only.
- **Tests:** 382 unit-test files (61k lines), plus 460 Python end-to-end scripts (68k lines) driven over the bench socket.
- **Why it's about 14 MB:**
  1. It uses the system WebKit.
  2. It's built with `-Osize` (5.39 → 4.65 MB, at the same launch time).
  3. Each chip gets its own build instead of a universal one, which would be 10.9 MB of binary instead of 5.4.
  4. The binary is stripped (`strip -x`).
  5. Heavy parts are downloaded only when someone wants them: the dev tools packages, the AI engine and the model.

## Extensions (18.5k lines)

**How they work on macOS:**
- Apple's `WKWebExtension` (macOS 15.4+) supplies the core.
- `Crx.swift` installs straight from the Chrome Web Store and checks the CRX3 signature and the extension id.
- `ExtensionShims.swift` (8k lines) adds the Chrome APIs WebKit lacks, such as bookmarks, history, downloads, sidePanel, offscreen and tabGroups. It does this with a ~230 KB script whose calls become native messages.
- It also works around WebKit bugs:
  - extension fetches lose SameSite cookies;
  - a worker's WebSocket deadlocks;
  - ports are lost when a worker restarts.
- Native messaging uses Chrome's host files, with each message framed as a 4-byte length plus JSON.

**→ Linux:**
- **Chrome extensions:** WebKitGTK 6 has no WebExtension API, so Seek would have to write the whole runtime itself, as Epiphany did. That's an L+ job: **not planned.**
- **User scripts** (`@match`, in their own content world, never in private tabs): direct to port, S.
- **AppleScript:** the Linux equivalent is a read-only list of tabs over D-Bus, S–M.

## The bench (Search's test socket)

**How it works:**
- A Unix socket, `bench.sock`, set to 0600 with the caller's user id checked.
- One JSON line in and one JSON line out per connection. There are about 489 commands: open, go, wait, text, eval, click, type, key, screenshot, probe and so on.
- It's off unless switched on, and the switch is backed by a keychain mark, so another program can't turn it on.
- The installed browser also requires a 32-byte random token.
- **Test worlds:** `SEARCH_PROBE=NAME` gives a separate folder, defaults and WebKit data store.
- **Bench tabs** are never selected, saved in the session or written to history. Out of sight they are laid out in a 1280×800 off-screen window, because WebKit only paints a page that has a size and a window.
- A shared Python harness (`Tests/split_view.py`) launches the app hidden, sends commands and wipes the world afterwards.
- `skill/search-bench/SKILL.md` teaches coding agents to use it safely.

**→ Linux:**
- **Adopt now (S–M):**
  - an `AF_UNIX` socket in `$XDG_RUNTIME_DIR`, with `SO_PEERCRED` to check the caller;
  - JSON lines on the GLib main loop;
  - `SEEK_PROBE` test worlds;
  - screenshots with `get_snapshot`.
- **Off-screen pages (M):** a forced-size unmapped window, or a headless compositor such as cage or weston.
- **Trusted input (M):** WebKitGTK's automation mode or a nested compositor. JS `dispatchEvent` produces untrusted events.

## Coding-agent control (`AgentControl`, `search-mcp`, `bench-mcp`)

**What the user sees:**
- A consent bar: "‹agent› wants to use Search", with Allow and Don't Allow, plus options "let it see my open tabs" and "always allow".
- Only a real mouse click can answer it.
- While an agent is allowed:
  - a dot on the active tab;
  - a Stop control;
  - nothing ever drawn over the page.

**The rules:**
- One agent at a time, paced at a burst of 8 and then 5 requests per second.
- The session ends after 5 minutes with no requests.
- http and https pages only; no downloads, cookies, camera or location.
- Ctrl and ⌘ keys are refused.
- Passwords, cards and one-time codes never leave the page, and they are blacked out in screenshots.
- Secret-looking query parameters are stripped from addresses.
- Each step is logged, without page content.

**What agents can do:**
- **Page outline:** landmarks, heading spans and repeated lists, each with an id made from its words, such as `§pricing`. An agent reads a few hundred bytes instead of the tens of thousands of the whole page.
- **Two MCP servers**, Python standard library only:
  - `search-mcp` drives the running browser;
  - `bench-mcp` starts a hidden test world and wipes it on close.
- **Element handles** (`p1.s3.e12`) die on the next read or navigation. A stale or covered element is an error, never a click somewhere nearby.

**"Always allow":** trust is tied to the code signature of the agent's parent program, `claude`. It expires 30 days after granting or 7 days after last use.

**→ Linux:**
- **Direct (S–M):**
  - both MCP servers port almost as they are;
  - the consent bar becomes a GTK widget;
  - the outline and masking scripts are plain JS;
  - pacing and the idle timeout carry over unchanged.
- **"Always allow" by code signature:** impossible, because Linux has no platform code signing. Ask every time, or allow for one session.

## AI (off in Search itself: `AI.shipped = false`)

**What the user sees:** Summarize and Ask About This Page, in a panel. Nothing is kept, and the answer is labelled as a model's reading.

**How it works:**
- **Providers:**
  - Search's own local engine: llama.cpp, pinned, sandboxed with no network or files, and handed the model on file descriptor 3 after a hash check;
  - Ollama, LM Studio, OpenAI, OpenRouter (signed in with OAuth PKCE), Anthropic and Gemini.
- **Requests:** an ephemeral session with **no redirects**, so a key only goes to its own host.
- **Prompt-injection defence:**
  - only visible text is sent, never hidden text or form values;
  - the page text is fenced between markers generated for each request;
  - the answer is checked for links, phone numbers or emails the page never contained.

**→ Linux:** M. Use `subprocess` with `pass_fds`, sandboxed with bubblewrap. The fencing and answer checks are portable as they are. **After 0.2.**

## Dev tools

- **Web Inspector:** WebKit's own, through private selectors. → Linux: the public `WebInspector.show()`, S.
- **Developer bar per site** (DevMode): the full address, the inspector, reload without the cache, and the cache off for that site. It turns on by itself for localhost and `.test` sites. → Linux: S.
- **A Chrome-style devtools UI written from scratch** (71k lines), shipped as separately downloaded, signed plugins. → Linux: **never.** WebKitGTK's inspector is public and complete.

## Build and updates

- `build.sh` assembles the `.app`. A dev build gets a yellow icon named after its branch.
- Releases are a DMG (built with dmgbuild) and the update feed.
- **The update feed is signed twice:** with the Developer ID code signature, and with ML-DSA-65. The ML-DSA check isn't enforced yet.
- **The updater** reads the feed hourly, verifies the ZIP and swaps the app in place, keeping a `.old` copy. It never relaunches on its own.
- → Linux: **no self-updater.** Distro packages or Flatpak handle updates. Marking dev builds is worth copying (S).

## What Seek should adopt

**Now:**
- the bench socket and test worlds, with a Python harness;
- an MCP server for tests;
- an isolated content world for all of Seek's own page scripts, with arguments passed as JSON only;
- a SKILL.md for agents;
- dev-build marking;
- the DevMode bar.

**After 0.2:**
- trusted input;
- an MCP server for the live browser, with consent;
- user scripts;
- AI;
- a D-Bus tab list.

**Never:**
- Chrome extensions, unless done Epiphany-style much later;
- custom devtools;
- trust based on code signatures;
- a self-updater.
