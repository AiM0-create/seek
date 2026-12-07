# Search teardown 5: import, passwords, forms, sync, profiles

Read from Search's source; nothing was run. Paths are in `Sources/Search/`; line numbers are approximate.

The Linux paths and the Chromium-on-Linux key details in this file come from the agent's own knowledge, not from Search's code.

## Import ("Bring Things Over", ImportPanel.swift)

### What you do

1. **The sheet opens and counts.** For each installed browser and profile it counts bookmarks, places, passwords, extensions and open tabs.
   - **Counting reads files only:** "nothing is decrypted, so nothing prompts until Bring them in is pressed". A test checks this.
2. **You choose:**
   - a browser and a profile (or all);
   - switches for bookmarks, history, passwords, extensions, open tabs, and spaces & pins.
   - **"Replace"** removes exactly the bookmarks that came from this browser last time. Passwords are never removed.
   - **"Brought before: 312 bookmarks, … 27 Sep"** comes from the import record.
3. **Bring them in.**
   - Passwords are read in the background; on macOS that is the one moment the keychain asks.
   - Bookmarks arrive at once; history is merged in the background.
   - Extensions are installed fresh from the Chrome Web Store, never copied.
   - Then spaces, then open tabs, taken from the snapshot made while counting.
   - **Each part reports one line,** for example "12 new bookmarks, 300 already here", or "Firefox has a primary password: export… and bring in the CSV file".
4. **File…** takes a Netscape bookmarks `.html`, a passwords `.csv`, Safari's ZIP export, or Search's own spaces `.json`. Files are recognised by their content, not their names.

### Where each browser keeps its data on Linux

| Browser | Folder |
|---|---|
| **Brave** | `~/.config/BraveSoftware/Brave-Browser` (Flatpak: `~/.var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser`) |
| Chrome | `~/.config/google-chrome` (`-beta`, `-unstable`) |
| Edge | `~/.config/microsoft-edge` |
| Chromium | `~/.config/chromium` (Snap: `~/snap/chromium/common/chromium`) |
| Vivaldi / Opera | `~/.config/vivaldi`, `~/.config/opera` |
| Firefox | `~/.mozilla/firefox` (Snap: `~/snap/firefox/common/.mozilla/firefox`; Flatpak: `~/.var/app/org.mozilla.firefox/.mozilla/firefox`) |
| Zen, Floorp, LibreWolf, Waterfox | `~/.zen`, `~/.floorp`, `~/.librewolf`, `~/.waterfox` |

### Finding profiles

**Chromium-family browsers:**
- **What counts as a profile:** the root folder, or any folder holding `Login Data`, `Bookmarks`, `History` or `Extensions`. `Guest Profile` and `System Profile` are skipped.
- **Names** come from `Local State` → `profile.info_cache[folder].name`.
- **The usual profile:** `profile.last_used`, then `last_active_profiles[0]`, then the most recently changed one.

**Firefox-family browsers:**
- Every `<folder>/*/places.sqlite`.
- Names come from `profiles.ini`. The usual profile is the `[Install*] Default`, or the one with `Default=1`.

### Reading files safely

- **Files are opened without following links,** must be regular files, and must resolve inside the browser's own folder.
- **Size caps:** 64 MB for JSON, 160 MB once decompressed.
- **Each SQLite database is copied together with its `-wal` and `-shm` files,** then opened read-only, because "what was written last is often still in '-wal'".

### Formats

**Chromium bookmarks** (`Bookmarks`, JSON):
- `roots.bookmark_bar.children` at the top level, then `roots.other` as "Other", then `roots.synced` as "Mobile".
- Only http(s) links are kept.

**Chromium history** (`History`, SQLite):
```sql
SELECT url, title, visit_count, last_visit_time FROM urls
WHERE hidden = 0 AND visit_count > 0 ORDER BY last_visit_time DESC LIMIT 3000
```
Times are microseconds since 1601: `t/1e6 - 11644473600`.

**Chromium icons** (`Favicons`):
- `icon_mapping JOIN favicon_bitmaps`, between 16 and 256 px, largest first.
- The page itself first, then the site's root.
- At most 400 hosts.

**Chromium open tabs** (SNSS files):
- **Which file:** the newest `Sessions/Session_*`, or else `Current Session`.
- **Header:** `"SNSS"` then version 1 or 3.
- **Frames:** `u16 size`, `u8 command`, then the body.
- **Commands used:**

  | Command | Meaning |
  |---|---|
  | 0 | which window a tab is in |
  | 2 | a tab's place in its window |
  | 6 | a page in a tab's history: skip 4 bytes, then tab, index, the address in UTF-8 (padded to 4), the title in UTF-16 |
  | 7 | which history entry is selected |
  | 9 | window type: anything but 0 is a pop-up or app, and is skipped |
  | 12 | pinned |
  | 16 | tab closed |
  | 17 | window closed |
  | 24 | history entries removed |
  | 25 | a tab's group |
  | 27 | a group's title and whether it is collapsed |

- **Limits:** at most 300 tabs. "A pin is never in a group."

**Firefox bookmarks** (`places.sqlite`):
```sql
SELECT b.id, b.type, b.parent, b.title, p.url, b.guid FROM moz_bookmarks b
LEFT JOIN moz_places p ON b.fk = p.id WHERE b.type IN (1,2) ORDER BY b.position
```
- Order: the toolbar, then the menu, then unfiled as "Other", then mobile. Tags are skipped.
- At most 64 levels deep, and loops are guarded against.

**Firefox history:**
- `moz_places` where `hidden=0`, `visit_count>0` and the date is set, newest first, 3,000 at most.
- Times are microseconds since 1970.

**Firefox open tabs:**
- **Files, newest that decodes:** `sessionstore-backups/recovery.jsonlz4`, then `sessionstore.jsonlz4`, then `recovery.baklz4`.
- **Decoding:** `"mozLz40\0"`, a 4-byte little-endian size, then one LZ4 block. In Python: `lz4.block.decompress(data[12:], uncompressed_size=size)`.
- **Windows:** skip pop-ups, private windows and taskbar tabs.
- **Each tab's page** is `entries[index-1]`.

**Firefox passwords** (`logins.json` and `key4.db`):
1. Unwrap `metaData` item2 using an **empty** password; it must read `"password-check"`. If it doesn't, the profile has a primary password, and you are told to export a CSV instead.
2. Get the master key from `nssPrivate.a11`.
3. **Two ways the key can be wrapped:**
   - **PBES2:** PBKDF2-HMAC-SHA256 then AES-256-CBC;
   - **PBE-SHA1-3DES:** in Python's `cryptography` this is in `hazmat.decrepit`.
4. **Each login field** is base64 DER, decrypted with AES-256-CBC or 3DES.

**Chromium passwords:**
- **Read both files:** `Login Data` **and** `Login Data For Account`. A signed-in Chrome without sync "keeps the passwords… in a second file".
- **On Linux:**
  - `v10` uses the fixed passphrase `"peanuts"`.
  - `v11` takes its passphrase from the Secret Service (libsecret), schema `chrome_libsecret_os_crypt_password_v2` with `application=brave`, or `chrome`, `chromium`, `microsoft-edge`. On KDE it comes from KWallet.
  - **Key:** PBKDF2-SHA1 with salt `"saltysalt"` and **1 iteration** (macOS uses 1,003), 16 bytes. AES-128-CBC with an IV of 16 spaces.
  - Newer versions put a 32-byte hash of the domain before the password; skip it.
- **Passwords stored without encryption are refused,** because "a password lying there in the clear is one only such a program would have put".
- **Counting needs no key:** `COUNT(*) ... WHERE blacklisted_by_user = 0 AND length(password_value) > 0`.

**CSV passwords:**
- **Column names** are matched without regard to case: URL is `url|login_uri|website|site`; user is `username|login_username|user|email`; password is `password|login_password`.
- Only http(s) sites; `android://` is refused.

**Cookies are never imported.**

### Merging what comes in

**Bookmarks:**
- With no bookmarks yet, they become the top level.
- **Otherwise they merge into the top level only if this browser "owns" it,** meaning it filled it first or 50% of its links are already there. If not, they go into a folder named after the browser.
- **Merging goes folder by folder:** a folder joins the folder with the same name, and a page already at that level is skipped.
- **Replace withdraws only if every profile read cleanly,** because "a file that didn't read is not an empty browser" (#375).

**History:**
- **Counts take the larger value, never the sum,** because "the same browser brought in again must not count every visit twice".

**Passwords:**
- Updated by host and user, so importing twice adds nothing.

**Open tabs:**
- Pinned tabs become pins. Other tabs are added asleep, skipping any address already open.
- Groups map to groups with the same name.

**The import record** (`import.records`): per browser, the date, the counts, and the ids of every bookmark it added.

## Passwords

**How Search keeps them on macOS (Vault.swift):**
- In the keychain, labelled `"Search"` so it never touches git's token or another app's entry.
- The time a password was last used is kept in the comment field, because "the keychain has no 'last used' of its own".
- **Lists never read the passwords themselves.** Each one is read separately, because reading all of them at once fails.
- **Matching a site:** the exact host first, then the same registrable domain, newest first.
- **Passwords are stored exactly as typed and never normalised:** "é typed and e + ◌́ are two passwords".
- **Showing a password** asks for Touch ID or your account password first.
- **"Never save" list:** `passwords.never`.
- **Profiles** all share the same passwords.

**→ Linux (M):**
- A libsecret schema, `app.seek.Password`, with host, user, scheme and last used.
- `password_search_sync` returns the attributes without the secrets, which matches "lists never read secrets". Read each secret on its own.
- There is no Touch ID. Use polkit, or locking and unlocking the collection, or leave the check out.
- **Not possible on Linux:**
  - Apple Passwords;
  - passkeys, since WebKitGTK has no built-in authenticator; security keys depend on how WebKit was built;
  - SecureInput.

## Filling in forms (Forms.swift)

**The script:** runs in the "Search" world and posts to `officeForms`. A frame may only send `focus`, and only if it has the same origin as the page.

**Which box takes the password:**
- `type=password`, or `autocomplete=current-password`, **and it must be masked**, so a fill never shows the password in clear text.

**Hidden decoy boxes are ignored:**
- smaller than 4×4 px;
- off the page;
- not visible;
- any of the 12 boxes around it at opacity 0;
- clipped away.

**Which box takes the user name:**
- The last box before the password that could hold a name.
- Boxes whose autocomplete says they're for a name, address, card, one-time code or new password are refused.

**Sign-in that asks for the user name first:**
- The page has at most one other box, plus a button.
- The host, path or button text looks like a sign-in. The button text is matched in several languages: next, continue, se connecter, anmelden, zaloguj…

**How a fill is done:**
- With the native `value` setter, then `input` and `change` events. "Assigning to .value behind a framework's back… leaves a sign-in button that stays grey."

**Noticing a sign-in was sent:**
- **Triggers:**
  - the form is submitted;
  - Enter is pressed in a box;
  - a button is clicked. The fields are captured before the page's own handler runs, because React apps swap the form out. The capture is valid for 1.5 s.
- **Only a password that was typed or filled counts.**
- **The save offer** appears if the page navigates within 45 s, or 1.5 s later without navigation.
- **A missing user name** is taken from the earlier name-only step on the same site, within 300 s.

**→ Linux (M):**
- The same script, with `register_script_message_handler(name, world)`.
- WebKitGTK doesn't say which frame a message came from. Either run the script in the main frame only, or have the frame report its own `location.origin`.

**Unsent typing (PageDrafts):**
- Real typing into a text field marks a frame as having a draft.
- On closing, each such frame is asked whether its fields still differ from their defaults.
- **→ Linux (S–M):** WebKitGTK can't run JS in a chosen subframe. Have every frame push its state as it changes.

**Cards and "My details" (MeCard):** later. **Email typo hints:** a table, S.

## Sync through a folder (Sync.swift, SyncMerge.swift): the one to port

**Why a folder:** "a dependency on Apple's servers for a browser that has none of its own… No account, no server, nothing of ours in between." It works with any folder: Dropbox, Syncthing, a shared disk.

**Files:** `<folder>/Search Sync/<scope>/<device>.json`. Each device writes only its own file.

**Format:**
```
{ format: 1, device, name?, scope, written,
  items: { key: { v: <canonical JSON>|null, t: <time>, d: <device> } } }
```
A `null` value marks something deleted.

**Keys:**

| Key | Holds |
|---|---|
| `space:<uuid>` | a space |
| `order:spaces` | the order of the spaces |
| `pin:…`, `order:pins:…`, `title:pin:…` | pins |
| `pinfolder:…` | pin folders |
| `bm:<uuid>` | `{title, url?}` |
| `kids:<folder>` | a folder's children, in order |
| (the app scope) | a list of settings |

**Never synced:** history, passwords, cookies, open tabs that aren't pinned, groups, private windows.

**The merge:**
1. **Stamp.**
   - Each changed item gets the time `max(now, the newest time already seen + 0.001)`. So "a Mac whose clock runs behind still wins over a value it already saw".
   - **Joining the folder for the first time stamps everything 0**, so "what is already in the folder wins… nothing here is lost".
   - **A guard against mass loss:**
     - if a whole kind of item vanishes when there were 5 or more, it is not deleted, because a file that didn't read is "far likelier than a choice";
     - items this version doesn't understand are never deleted.
2. **Merge.** For each key, the winner is:
   1. the later time;
   2. then the higher device id;
   3. then a deletion beats a value;
   4. then the larger value.

   That gives the same answer on every device, in any order.
3. **Prune.** Deletions older than 365 days are forgotten. Spaces are applied first, then folders, then pins. The home space is never removed.

**When it runs:** 2 s after a local change, when the folder changes, every 30 s, and when the app comes to the front.

**→ Linux (M):** `Gio.FileMonitor` and a 30 s timer. If the keys and shapes match, it could even sync with Search on a Mac.

**iCloud sync:** needs Apple's entitlements, so it's impossible on Linux. Its rules in SYNC.md are still a good spec.

## Profiles

**Data model:**
- `profiles.json` holds `{id, name, home, downloads?}`. "Personal" has a fixed id.
- **Each profile has its own WebKit data store, history, bookmarks and session.**
- **Shared by all profiles:** settings, extensions, passwords and icons.
- **A space other than the first can have its own store too,** unless it shares sign-ins.
- **Deleting a profile removes everything that's its own.**

**Test worlds:** test runs get their own folder, `Search (<world>)`. "Sharing them once cost a person their pinned tabs."

**Backups:** 14 daily, 30 shrunk, and deleted after 7 days.

**→ Linux (M):**
- `WebKit.NetworkSession.new(data_dir, cache_dir)` per profile; `new_ephemeral()` for private windows.
- Web views that should share a session must use the same NetworkSession object.

## Order to port to Linux

1. **The safe-read helpers** (copy the database with `-wal` and `-shm`, don't follow links, stay inside the browser's folder, size caps) **and the import record.** S.
2. **Bookmarks and history from Brave and other Chromium browsers,** with profile discovery and the count-first panel. S.
3. **Open tabs from Chromium session (SNSS) files.** M.
4. **Chrome, Edge and Chromium** as more rows in the same table. S.
5. **A password store in libsecret.** M.
6. **Chromium passwords** (v10/v11, 1 iteration, both Login Data files) **and CSV.** M.
7. **The forms script, the save offer, and the accounts list.** M.
8. **Firefox:** places, then sessions, then key4. S, S, M.
9. **Profiles,** each with its own NetworkSession; session cookies kept across restarts. M.
10. **Unsent typing (PageDrafts).** S–M.
11. **Sync through a folder.** M.
12. **Later:** cards, My details, email typo hints.

**Not possible on Linux:** importing extensions, passkeys, Apple Passwords, iCloud.
