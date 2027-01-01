# Everything Seek does

- **One field.** `Ctrl+L` to go somewhere, `Ctrl+T` for a new tab. Type an
  address and you go there. Type words and you search (Brave Search by
  default). It finishes addresses from your own history and suggests your open
  tabs. Nothing you type leaves the machine until you press Enter.
- **Brave's ad blocking.** Ads, trackers and cookie notices are blocked by the
  same filter lists Brave uses: EasyList, EasyPrivacy, uBlock Origin's lists,
  Brave's own lists and EasyList Cookie. Brave's engine,
  [adblock-rust](https://github.com/brave/adblock-rust), turns them into about
  175,000 WebKit rules. WebKit applies them before a request is even sent, so
  there's nothing for JavaScript to do. On the sites the lists name, small
  scripts take out the ads a site serves itself. The lists refresh every 4 days in the
  background. You can turn blocking off for one site from the site menu
  (click the site at the foot of the tab column).
- **Privacy by default.** Third-party cookies are blocked, and WebKit's
  Intelligent Tracking Prevention is on. Private windows (`Ctrl+Shift+N`)
  keep nothing.
- **Tabs that stay out of the way.**
  - Pin tabs (`Ctrl+D`) and they become icons at the top. Closing a pin only
    unloads it, and it returns to its pinned page next time.
  - Drag rows to reorder them.
  - `Ctrl+K` finds an open tab by name.
  - `Ctrl+S`, or the button beside the window's own, folds the column to icons.
    With "Collapse to icons" off (Settings, Appearance), or at the top or bottom, they go
    away: move the pointer to that edge and they slide out over the page.
  - They can be on the left, the right, the top or the bottom (Settings,
    Appearance).
  - `Ctrl+Alt+S` puts the tabs of each site in a group. A link can open in a
    group with its page (Settings, Tabs).
- **Peek.** Shift+click a link (one that opens a new window too) to open it
  in a panel over the page. `Esc`, `Ctrl+W`, a click outside it, or × closes
  it. "Open as Tab" keeps it without reloading. `Ctrl+F` searches the page in
  the Peek; `Ctrl+L`, `Ctrl+T` and `Ctrl+K` open the field over it, and going
  somewhere from the field puts the Peek away.
- **Many tabs.**
  - `Ctrl+Tab` goes back to the last used tab; hold it to see them as cards.
  - Two pages side by side: drag a tab to the page's edge, `Alt+click` a link,
    or press `Ctrl+Alt+N`. Drag a tab out of the window to give it its own.
  - Links from other apps open in a small window. Keep moves the page into Seek.
  - What plays out of sight has a row at the foot of the column.
  - Old tabs can close themselves (off by default).
- **Bookmarks, history and downloads** each have a page you can search.
  Settings, General brings bookmarks and history over from Brave, Chrome, Edge or Chromium.
  `Ctrl+Shift+D` keeps a page and shows where. Drag bookmarks into order, open
  a folder as a group, keep all tabs in one (the menu), or show a bar of them
  above the page (`Ctrl+Shift+B`).
- **Downloads sort themselves**, if you like: a folder for each site you choose, and the rest by type
  (Pictures, Videos, Music, Documents, Archives, Apps).
- **Passwords** are kept in the desktop's keyring and offered in sign-in forms.
  A sign-up form is offered a new strong one.
- **Boards** (`Ctrl+Shift+E`): links, YouTube videos, pictures and notes for a project, side by side.
  `Ctrl+Shift+S` saves the page you're on; a right click saves a picture or a link. A video plays over
  the board. Everything stays on this computer.
- **Collect Data** (`Ctrl+Shift+X`, or the page's menu) reads what the page lists into a table under it:
  products, search results, posts, the rows of a real table. A value that is missing stays empty in its own row.
  - Choose another list from the menu, or press **Pick on the Page** and click one of the things you want.
  - **Columns** unticks and renames them. **Remember** has them ready the next time on that site (never in a private window).
  - **More Pages** goes on by the site's own Next or Load More, or by scrolling, up to the number of pages you chose. It
    waits over a second between two, stays on the site, and **Stop** keeps what it has.
  - **Copy** it, or **Save** it as a spreadsheet (CSV), JSON or Markdown. A value that begins like a formula is saved as
    plain text, so a page can't put one in your spreadsheet.
  - With a model connected, say what you want in words. It gets your words and three values of each column, and only
    chooses columns: every value in the table is the page's own.
- **Ask a model about the page** (`Ctrl+Shift+A`): connect your own at `seek://models`: Ollama on this
  computer, Claude, OpenAI, Gemini, Mistral, Groq, OpenRouter, or any address that speaks OpenAI's
  language. Nothing is sent until you ask. Subscriptions (ChatGPT Plus, Claude Pro) work on their own
  site only, which Seek opens beside the page.
- **Sync** (Settings, General): bookmarks, history, settings and, if you turn it
  on, passwords. It goes through a folder your computers share already (Google
  Drive, Dropbox, Nextcloud, Syncthing), encrypted with a phrase only you have.
- **Links.** Middle-click or `Ctrl+click` opens a link in a background tab;
  `Ctrl+Shift+click` opens it in front.
- **Back and forward.** `Alt+←`/`Alt+→`, `Ctrl+[`/`Ctrl+]`, the mouse's side
  buttons (buttons 8 and 9), or a two-finger swipe on a touchpad.
- **Tabs that sleep.**
  - A tab you haven't looked at for 10 minutes gives its memory back.
  - While open pages hold more than 300 MB, tabs you left over 2 minutes ago
    sleep early. The page you were on before this one stays ready, and so does
    any that is still doing something. Settings changes the amount.
  - Open many links at once and only the first few load, more when there is
    room. The others load when you go to them.
  - *Keep this site awake*, in the site card, leaves a site's tabs alone.
  - *Start with sound*, in the site card once you have listened to something there: its videos play as the page opens.
  - When you return, it comes back with its back/forward history, its scroll
    position and what the site kept for the visit (sessionStorage).
  - Tabs playing audio, sending something, in a call or with something typed in
    them stay awake, and so do pinned tabs.
- **Session restore.**
  - Your windows and tabs come back on the next launch.
  - Only the tab in front loads. The rest load when you click them.
  - At most six pages load at once out of sight, so restoring a big session
    or opening many links doesn't stall the window.
- **Translate a page** (`Ctrl+Shift+Y`, the address bar's button, or a right click).
  - The words change where they are; links, pictures and code stay. What is on the screen comes first, and what the page
    adds later follows. **Show Original** puts everything back. The site's next page is translated too.
  - It happens on this computer, with Firefox's engine and Mozilla's models. The engine (5 MB) and a language (15 to 50 MB)
    are downloaded the first time they are needed. Between two languages neither of which is English, it goes by way of
    English. It works in a process of its own that ends a little after the last words.
  - Right-click the button to always translate a language, or not to offer it. Settings, Browsing has the language you read
    and the ones kept.
  - Frames inside a page and words in pictures aren't translated.
- **Without the address bar** (Settings), back, forward and reload are beside the tabs, and Float, Translate and the page's menu at their foot.
- **Reading mode.** `Ctrl+Shift+R` strips the page down to the article.
- **Hide anything, for good.**
  - `Ctrl+Shift+H`, then click a banner or overlay to remove it. Use `↑`/`↓`
    to pick a bigger or smaller part of the page.
  - It stays hidden on that site, before the page draws.
  - Bring hidden elements back from the site menu.
- **Floating video.** `Ctrl+Shift+P` moves the playing video into a small
  window of its own. It keeps playing while you use other tabs. Drag it by any
  part of the picture, click to pause, and the buttons for 15 seconds back or on,
  the place in the video and mute come with the pointer. **Keep on Top…** opens the
  desktop's menu, where Always on Top is. Without it, a video plays on in its tab
  when you go to another, with a small player in the column. Settings, Tabs, "Float videos by
  themselves" has it come along instead, and go home when you return.
- **A music player.** The same button makes one for a song or a podcast (YouTube, YouTube
  Music, a page that plays sound): cover, name, previous, play and next. The page stays in
  its tab. Each of the two windows has a button for the other.
- **Mute a tab** with the speaker on its row.
- The rest: find on page (`Ctrl+F`, then `Ctrl+G`/`Ctrl+Shift+G` for the
  next and previous match), zoom, downloads to `~/Downloads`, permission prompts
  for camera, microphone and location, dark mode that follows GNOME, and the
  web inspector (`F12`).

- **Accessibility** (Settings, Accessibility): colours that look alike to colour-blind eyes moved apart, in Seek and in
  every page; a smallest text size; underlined links; stronger contrast; less motion.

All the shortcuts are under `Ctrl+?`.

## Look and motion

There's no title bar. The window buttons sit in the top corner of the tab
column. Pinned tabs are 30×30 letter or icon squares at the top, tab rows are
28 px with a "+ New tab" row, and the site with its lock sits at the foot.
The column is 232 px wide; drag its edge to resize it between 176 and 440 px.
The page is a white card with 10 px corners and an 8 px gap on an off-white
ground, in Search's light and dark greys. It follows GNOME's dark style.

Motion uses Search's own spring timings. The selected tab's highlight glides
between rows, and rows make room as tabs open, close or move. A pressed tab
gives slightly, and the address field settles in. Power-saver mode turns the
springs into short eases, and GNOME's "Reduce animation" makes everything
instant.

On the developer's machine (GNOME, Wayland) the window shows in about 0.62 s,
where the GTK 3 version took 0.70 s measured the same way, and animations
run with every frame under 20 ms (longest 17.6 ms).

Seek updates itself: once a day it asks GitHub for a newer version, and sends
nothing about you or the Seek you have. What comes has to be signed with
Seek's key. It starts with the next start, or at once from the card, and the
last one that worked is back if it doesn't start. Settings, About has the
switch and **Check Now**.
