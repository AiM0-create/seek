# How Search works: a teardown for Seek

These notes take apart **Search** (https://github.com/driceroland/Search), the macOS browser Seek is modelled on.
- **What was read:** all of its source, 234k lines of Swift. Nothing was run.
- **How:** six read-only passes, one for each area. Each pass reported what you see, how it works (with file and line references and exact numbers), and what it would take on Linux with GTK 4 and WebKitGTK 6, rated S, M or L for difficulty.
- **About REA:** REA (morluto/rea) is built for compiled apps and running programs. For a full source repository its own instructions say to use ordinary repository tools, so it would only add something when checking the shipped Search.app against the source.

| Area | File |
|---|---|
| Windows, the column, tabs, pins, folders, groups, spaces, split view, sleep, loading turns, auto-close, Ctrl+Tab, little window | [01-window-column-tabs.md](01-window-column-tabs.md) |
| The address field, suggestions and their ranking, typo forgiveness, keywords, Tab to search, history, bookmarks, the Home grid, the address at rest, Clean Link, the status line | [02-field-navigation-bookmarks.md](02-field-navigation-bookmarks.md) |
| Ad blocking and list conversion, YouTube, privacy, permissions, pop-ups, memory (Trim, Stuck, tab memory) | [03-shield-privacy-memory.md](03-shield-privacy-memory.md) |
| The palette, the Plate page kit, Settings and its search, Welcome, dark pages (Dusk), reading mode, downloads, themes, media, page tools | [04-pages-look-media-tools.md](04-pages-look-media-tools.md) |
| Import (Brave, Chrome, Edge and Firefox formats and keys), passwords, filling forms, sync through a folder, profiles | [05-import-passwords-forms-sync.md](05-import-passwords-forms-sync.md) |
| Extensions, AI, coding-agent control, the test bench, dev tools, build and release | [06-extensions-ai-agents-bench.md](06-extensions-ai-agents-bench.md) |

## Five things that matter most for Seek

1. **Search doesn't ship EasyList.**
   - Its built-in blocker is fewer than 100 hand-picked rules.
   - Converting public lists only runs for subscriptions you opt into, and that converter drops every cosmetic exception (`#@#`). So the "hide every `svg`" bug Seek has can't happen in Search.
   - Seek compiles about 165,000 Brave/uBlock rules.
2. **It's small because it adds little.**
   - It uses the system's WebKit and has no third-party code.
   - The binary is built for size and stripped, with one build per chip.
   - Heavy parts (the dev tools, the AI engine) are downloaded only when someone wants them.
   - At rest it uses 40.8 MB with one page process. Search worked for that: no GPU or network process at launch, and lazy web views. Each extra lazy tab costs about 110 KB.
3. **Memory has three levers, and all of them work on Linux:**
   - **Sleep:** 30 min by default, sooner under memory pressure, one tab at a time;
   - **Trim:** hand freed memory back after a big spike. On Linux glibc's `malloc_trim` really returns it;
   - **Stuck:** end a page process that keeps burning CPU after its tab let go.
4. **Its data files are plain JSON:** session, pins, spaces, bookmarks, history, sync.
   - Seek can use the same shapes.
   - Folder sync could then even work with Search on a Mac.
5. **Some things can't be done on Linux:**
   - Chrome extensions, because WebKitGTK has no extension API;
   - the glass window, because Wayland has no blur;
   - picture in picture;
   - placing windows exactly;
   - passkeys, Apple Passwords and iCloud;
   - a global hotkey on Wayland, except through the GlobalShortcuts portal.
