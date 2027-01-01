# Changelog

## 0.4.0 (2 January 2027)

- **Pages in another language can be translated, on this computer.** The address bar offers it, or `Ctrl+Shift+Y`, or a right
  click. The words change in place, what is on the screen first, and *Show Original* brings the page back. No word of it is
  sent anywhere: the engine is the one Firefox uses, and each language comes from Mozilla the first time it is needed.
- **Every request a page makes costs a quarter of what it did.** The ad blocker's rules took 3 to 7 ms of the page's time for each
  picture and script; now 0.8 to 1.6. The same things are blocked, but for a few filters that looked for an address inside
  another's query. Seek makes its rules again once, after this update.
- **Videos start by themselves on sites you listen to,** sound and all, as in Brave: YouTube's often waited, because
  the engine held it for a click. The site's card has the switch, *Start with sound*.
- **Pages with many fonts come up to two seconds sooner.** For every font name on a page the web engine compared two hundred
  stand-ins one by one, again in each tab. Seek's helper in the page now gives it the answer; the fonts are the same.
- **Hide the address bar and its buttons stay,** with the tabs: back, forward and reload at the top, Float, Translate and the
  page's menu at the foot. Folded to icons, they are icons.
- **Half the memory with no page open:** 60 MB instead of 104. The web engine's graphics start with the first letter you
  type and the dictionary after the first page, instead of with the window. On disk Seek takes 10 MB instead of 13.
- **The column folds to icons** with `Ctrl+S`, and its page stays beside it. Settings, Appearance, "Collapse to icons" has it
  go away altogether, as before.
- **A video can come along** in the small window as you leave its tab, and be back in its page when you return. It is off as Seek
  comes: what plays goes on in its tab, with its controls in the column. Settings, Tabs, "Float videos by themselves".
- **The floating window has the play button in its middle,** with 15 seconds back and on beside it, and a thin line for the
  place in the video.
- **A space's colour tints the whole window,** and pinned tabs fill the width of the column.
- **Calls show their picture again** where `gstreamer1.0-plugins-bad` is installed beside an NVIDIA card.
- **YouTube's mixes start sooner,** and without "Experiencing interruptions?": the player waited for its list after the ad
  was taken out.
- **The speaker on a tab mutes it.** It was only a sign: a click on it opened the site's card. A muted tab keeps the sign,
  crossed out.
- **Songs and podcasts float as a small music player:** the cover, the name, previous, play and next. The page stays in its
  tab, and the player goes on to the next song with it. A button there shows the video instead, and the other way round.
- **Back from the floating window, the page is there at once** instead of being put together before your eyes.
- **The floating video has its own buttons.** Play, 15 seconds back and on, the place in the video, mute, back to its tab and
  close come with the pointer. No title bar: drag it by the picture, and click to pause.
- **A long title of something playing no longer widens the column.**
- **Videos can play on the graphics chip** where `gstreamer1.0-plugins-bad` is installed; the install steps now include it.

## 0.3.0 (2 January 2027)

- **Pages come sooner and scroll more smoothly.** The ad blocker's 28,000 rules for what to hide on every site were weighed in
  each page and each frame inside it, over a tenth of a second every time. Now a page only gets the ones for what it has. Seek
  no longer waits for the disk as pages open, big sites keep what they have drawn, and the mouse wheel glides.
- **Hiding something no longer hides other things on the same site.** What was hidden among Google's results could cut a strip off
  Google Maps.
- **Seek is written in Rust now,** in place of Python. It opens sooner and takes about 40 MB less, and your tabs, history,
  passwords and settings stay as they are.
- **Collect Data turns what a page lists into a table,** to copy or save as a spreadsheet, JSON or Markdown: products, search
  results, the rows of a table. It can go on to the next pages, remembers the columns you want for a site, and a model of your
  own can choose them from your words. `Ctrl+Shift+X`, or the page's menu.
- **Seek updates by itself,** from the first signed release on. Once a day it asks GitHub for a newer version, without a word about you. One that is signed with
  Seek's key comes in the background and starts with the next start, or at once from the card. If it fails to start, the last
  one that worked is back. Settings, About switches it off.
- **Video calls can be made in Seek itself,** also straight from one home to another. They are new, so meeting links still go to your other browser until you switch that
  off in Settings, General.
- **Escape as a page starts no longer leaves its tab loading for ever.** The tab says it was stopped, and Reload brings the page.
- **No crash when the pointer leaves a tab's icon.** Moving off the icon of a tab in the column could close Seek.
- **The window's buttons grow as the pointer comes near,** the nearest one most, so they're easier to hit.
- **Collapsed tabs come out sooner.** They no longer wait for the pointer to touch the very edge: at the top or bottom, being
  where the tabs will be is enough, so a dock at the bottom of the screen stays away.
- **Tabs can be dragged out on Wayland.** Let one go outside the window, or on the middle of the page, for a window of its own;
  at the page's side it opens beside the page, the tab in front too.
- **Tabs step clear of a hiding dock.** With the tabs on the dock's edge, they move in above it when it comes out.
- **Hidden tabs come out on the way.** At the top or the bottom, a quick move towards them is enough, even one that ends up on
  the desktop's own bar.
- **Meeting links open in your other browser.** A Meet, Zoom or Teams link is offered to it, and after the first yes goes there
  by itself.
- **Sites can ask for the camera,** once Settings, Privacy lets them. Each one still asks before it opens.
- **The address bar is there from the start,** with back, forward and reload, whichever side the tabs are on. Settings,
  Appearance can put it away, and the main menu brings it back.
- **Settings are found in everyday words.** "Move tabs to the bottom", "hide address bar" or "change search engine" find their
  setting, and Ctrl+L offers it too.
- **Closed windows give their memory back again.**
- **Closed and sleeping tabs give all of it back.** WebKit left an empty process of 8 MB behind for nearly every one; they now end by themselves.
- **A tab can be dragged into another window,** onto its tabs or its page. A window left without tabs closes.
- **Backspace gets past the first letter** in the search box: the address filled in no longer comes back as you delete it.
- **Hidden tabs moved to another side** stay hidden there, instead of standing half out.
- **Keep on Top** on the floating video opens the menu with Always on Top, in one press.
- **The camera switched off is said,** with the switch, when a page asks for it. **Restart Now** makes it count at once, and
  your tabs come back.
- **A finished download can be opened** from the notice, or shown in its folder.
- **Save Page…** in the page's menu keeps a page with its photos, as one file. Drawings in the SVG format are left out: WebKit can't bring those back.
- **Right-click on a page** offers Bookmark, Save to a Board, Find, Reading Mode, Save and Print; on chosen words, a search for them.
- **Find marks where you are** in orange, among the yellow.
- **Menus and hover tips are Seek's own greys,** and a tab's menu no longer hides its last line, Close.
- **The address box opens in its place** in a new window, and stays there while the window's size changes.
- **Peek opens under the address bar,** not across it.
- **Tabs in a row have more room:** the site's name is in the address bar, so the row leaves it out.
- **Open Image in New Tab** in the right-click menu of a picture.
- **More of a name shows on the tabs in a narrow window** when they stand in a row.
- **Notices with something to press:** Undo after a bookmark is removed, Try Again after a failed download, Open Board after
  something is saved to one, See Them after old tabs are closed, Turn On when pages aren't darkened.
- **A site that couldn't be reached is no longer called not secure.**
- **The page menu's lines have room at their ends** like every other menu's.
- **A new window is as big as the one it's opened from.**
- **A muted video isn't taken for sound:** no speaker on its tab, and it no longer keeps the screen on.
- **The floating video has the video's own shape,** without black edges, and the page it left has Bring It Back to press.
- **Float is a button now,** in the address bar while a page has a video, and in the video's right-click menu.
- **YouTube's floating video sits straight,** with no black band above it and nothing cut off below.
- **Settings stays in one tab.** Sync, Passwords, Spaces and the rest open where you are instead of each in a new tab, with
  "Settings" at their top to go back to the section you were in, scrolled as you left it. Back and Forward work between
  all of Seek's own pages.
- **Board folders are frosted again** with Glass on, under any colour and pattern.
- **Video calls are one switch** in Settings: in your other browser, or not.
- **Spaces are there from the first one,** with + for the next, instead of showing up once there are two.
- **The welcome says Not Now** where going on brings nothing over.
- **The screen stays on** while a video plays with sound.
- **Separate the Two Pages** is in the main menu and the page's.
- **A page's site card scrolls** where it's taller than the screen, instead of vanishing.
- **A board's pictures no longer blink** when something on it changes.
- **The tab in front is whole.** With many tabs in a row, a new one could stay half behind the edge.
- **Everything by mouse too.** The address bar has a menu for the page: bookmark, copy the address, find, zoom, reading mode, float
  the video, print. Collapsed tabs have a button there that brings them back. The main menu can reopen a closed tab, find an open
  one, open a page beside this one, and go full screen. Right-click a link to open it beside the page.
- **Easier the first time.** A page that didn't come says why, with Try Again, and never with a green lock. An empty window
  has a button to search or enter an address. New Tab is in the menu. Private windows
  say what they do, and have a violet edge.
- **Skins for board folders.** Right-click a folder on the boards page, or press the brush on its board, for one of nine
  colours and five patterns. A folder no longer shows its first picture as its background.
- **Accessibility,** a section of its own in Settings: colours moved apart for colour blindness (in Seek and in pages),
  a smallest text size, underlined links, stronger contrast and less motion. All off at first.
- **Seek is now under the GPL,** version 3 or later, instead of MIT: anyone who shares their own version keeps its code
  open too. The parts from Search stay under MIT, as THIRD_PARTY.md says.
- **Stronger ad blocking.** On the sites the lists name, small scripts now go after the ads a site serves itself,
  such as sponsored posts on Facebook, Instagram and X, and its checks for a blocker. Other sites get nothing and load as
  fast as before. Turning blocking off for a site turns these off too. Run `install.sh` again to build them.
- **See what each tab uses.** Rest the pointer on a tab and its name gives way to its memory. Tab Memory, in the menu, lists
  every open page, the heaviest first, to put to sleep or close. Run `install.sh` again to build the part that weighs them.
- **Glass, if you like it.** The frame round the page as frosted glass over your wallpaper.
  Settings, Appearance turns it on and sets how strong it is; it's off at first.
- **Open pages are kept to a share of your memory.** Past a quarter of it, the tabs unused longest sleep early, until the
  rest fit. Settings, Tabs changes the share or turns it off.
- **Many tabs cost about what a few do.** Only the page in front and the last ones you used stay ready; while pages hold
  more than 300 MB, the others sleep after 2 minutes. Settings, Tabs changes the amount or turns it off.
- **Sleeping loses less.** A page wakes with its sessionStorage, where some sites keep a sign-in or half a form. An upload,
  a page still being written to and a track paused in the last two hours keep their tab awake. Scrolled panels in a page
  keep their place, and a page waiting for its pop-up, a sign-in say, doesn't sleep before the answer comes.
- **Tabs sleep after 10 minutes,** not 30, and a page gives memory back sooner. If you chose a time yourself, it stays.
- **YouTube without its ads, and without the wait.** The player now asks for a video that comes with no ads, so it no longer
  holds the video back for as long as the ad would have been. Shorts and playlists too.
- **Safer.**
  - A link that opens another app asks first, naming the site, and links to other computers' files are refused.
  - A page's address shows when its page is there. A popup has no address until then.
  - A site with a bad certificate you let through no longer gets the lock, and a Peek says when a page isn't secure.
  - Sharing your screen has a question of its own, asked every time.
  - Your profile's folders are closed to other people on the computer, and pictures of pages go when Seek quits.
  - A download's name can't hide what it is, and a long address keeps the end that says whose it is.
  - Started from a folder with someone else's files in it, Seek runs none of them.
- **A page that hangs can be stopped.** Seek says it isn't responding and offers to wait or stop it; your other tabs go on.
- A page that keeps stopping isn't reloaded for ever.
- **Reading mode finds the article better.** It leaves out comments and rails of links, keeps articles that cite many
  sources, and reads old pages that use line breaks for paragraphs. The opening picture, byline and first paragraphs come
  along, late-loading pictures show, and films and charts stay. It follows light and dark, and says so when a page has no
  article instead of showing its menus.
- **You stay signed in after a restart**, on the sites whose sign-in has no expiry too. Seek keeps those cookies for two
  weeks from when it was last used, in a file only you can read, one for each space with sign-ins of its own. Private
  windows keep none, clearing the site data clears them, and with "Open the tabs from last time" off they aren't kept.
- **Tab groups and pin folders.** Right-click a tab, "Move to Group", or press `Ctrl+Alt+G`: its tabs sit together under a
  coloured heading. Click the heading to fold it; the page in front keeps its row. Drag tabs in and out, or a heading to
  move the whole group. Pins go in folders the same way, and are rows with their names there. Groups come back with the
  session, and a closed tab comes back into its group.
- **Spaces:** rows of tabs that take turns in the column, each with its own name, icon and colour. A space has sign-ins,
  history and bookmarks of its own, or shares another's. Swipe sideways over the tabs, press `Ctrl+Alt+1` to `9`, or
  click its icon at the column's foot. Tabs in the other spaces stay as they were, still playing. Drop a tab on an icon to
  move it. Settings and passwords are the same in every space.
- **https first** no longer misses an address you go to while another page is still loading. It opened over http before.
- **Dark pages for sites that have none** (Settings, Appearance; off at first). While Seek is dark, light pages are
  darkened in their own colours and pictures are left alone. `Ctrl+Shift+L`, or the site's card, switches one site.
  Frames inside a page from other sites keep their own colours.
- **Passwords**, kept in the desktop's keyring. Click a sign-in box and your accounts for the site hang from it; nothing
  is filled until you pick one. After a sign-in that worked, Seek offers to keep it. `seek://passwords` lists them, and
  they can be brought from Brave, Chrome, Edge, Chromium or a CSV file. One saved over https is never offered to an http
  page. Sign-ins inside a frame from another site aren't filled yet.

## 0.2 (23 December 2026)

### New

- **Seek's own pages:** Settings (`Ctrl+,`), History (`Ctrl+H`), Downloads (`Ctrl+J`), Bookmarks (`Ctrl+Shift+O`) and
  Closed Tabs, each with a search.
- **Bring things over** from Brave, Chrome, Edge or Chromium: bookmarks, history and open tabs. It counts first, and
  only reads the other browser's files. No passwords yet.
- **Bookmarks** (`Ctrl+Shift+D`), with folders and an HTML file in and out. A folder named Home fills the new tab's grid.
- **The field:** finishes an address from one letter, forgives a slip, searches a site (`Tab`, or `yt cats`), and finds
  bookmarks and Seek's own pages. `Ctrl+K` lists the last used tabs first.
- **The address above the page**, if you want it (Settings, Appearance).
- **Two pages side by side:** drag a tab to the page's edge, `Alt`-click a link, or press `Ctrl+Alt+N`.
- **`Ctrl+Tab`** goes back to the last used tab; held, it shows them as cards. `Ctrl+PgDn` still goes to the next one.
- **A small window for links from other apps.** Keep moves the page into Seek without loading it again.
- **A tab dragged out of the window** gets a window of its own.
- **A row for what plays out of sight,** with play and pause, and a preview when you rest on a pin.
- **Tabs that close themselves** after 12 hours to a month, if you ask for it. They're listed for 30 days.
- **Copy Clean Link** (`Ctrl+Alt+C`) leaves the trackers out.
- A welcome on the first start, and a logo.

### Better

- **Pages keep their icons and pictures.** Ad blocking no longer hides things that aren't ads.
- **Ads on YouTube** are skipped.
- **Less memory:** new filter lists are prepared outside the window's process, and idle tabs sleep sooner when the system
  runs short.
- **http pages** are asked for over https first.
- **Look-alike names** in other alphabets are shown as what they are.
- A waking tab shows its page as it was until it's back.

### Fixed

- A crash as Seek started, when two threads opened the graphics drivers at once.
- A tab lost its name when it went to sleep.

## 0.1

The first version: a column of tabs, one field, and Brave's ad blocking.
