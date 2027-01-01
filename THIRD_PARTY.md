# Other people's work in Seek

## Search

Parts of Seek are from, or follow closely, the macOS browser
[Search](https://github.com/driceroland/Search): the scripts for YouTube,
reading mode, dark pages and sign-in forms, some rules of the ad blocker, and
how tabs are put to sleep. Its licence:

> MIT License
>
> Copyright (c) 2026 Office Commun
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

## Blood Browser

Collect Data follows ideas from the documentation of
[Blood Browser](https://bloodbrowser.context.dev/) (MIT, Context.dev): reading each
value from its own record, filling in a table's merged cells, and what a page says of
itself. None of its code is here.

## adblock-rust

`adblock-compiler` is built with Brave's
[adblock-rust](https://github.com/brave/adblock-rust), under the Mozilla Public
License 2.0. Cargo downloads it as it builds; none of its code is here.

## Bergamot and Mozilla's translation models

`seek/bergamot.js` is the script of [Firefox's translation engine](https://github.com/mozilla/translations),
version 3.0, unchanged but for spaces at the ends of lines, under the
[Mozilla Public License 2.0](https://www.mozilla.org/MPL/2.0/). The engine itself and the
models (MPL 2.0 too) are downloaded from Mozilla when a page is first translated; none is here.

## Rust packages

Cargo downloads these as it builds, each under its own licence; none of their code
is here. Seek itself: the GTK, libadwaita, WebKitGTK, libsoup and libsecret bindings
of [gtk-rs](https://gtk-rs.org) and what they need (MIT, Apache-2.0, and a few under
Zlib, BSD or the Unlicense). The video call helper: [str0m](https://github.com/algesten/str0m)
(MIT or Apache-2.0) and what it needs (the same, and ISC, BSD-3-Clause and CC0).

## Filter lists

EasyList, EasyPrivacy, EasyList Cookie, uBlock Origin's and Brave's lists are
downloaded from their makers on the first launch, each under its own licence.
None is included here.
