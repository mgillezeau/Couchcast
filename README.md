# CouchCast

Couch-to-TV torrent streaming. A PC docked to the TV (built for a **ROG Ally**
plugged into a Samsung Frame over HDMI) does the downloading and playing. Your
phone is the remote.

- **Phone:** search for something to watch (or paste a magnet link). Pick a
  title and CouchCast recommends a version, balancing quality, size and how
  available it is. You see estimates like *"1080p · 2.1 GB · starts in ~20 s ·
  plays smoothly"*. Tap **Download**; when it's ready to watch your phone
  says so, with a **Play on TV** button. Nothing ever starts on the TV by
  itself, so it won't cut off what's on.
- **TV:** a full-screen home screen with Continue Watching, current downloads
  and a QR code for the phone. Videos play full screen in [mpv](https://mpv.io),
  which handles virtually any format, so there are no TV codec problems.
- **Remote:** while something plays, Home shows it with the controls right
  there: scrub bar, pause, back 10 s / forward 30 s, previous / next episode,
  subtitles on/off, audio and subtitle tracks, **Jump to** a time, volume,
  stop. On other tabs, tap the bar at the bottom for the same remote.
- **A real library:** episodes are grouped into shows, even across torrents
  (a season pack plus a single episode you grabbed later end up in one show).
  Each show has a page with artwork, a description, season tabs and an episode
  list with stills, so you can see what you've watched and what's next.
  Movies get their own section.
- **Come back later:** your position is saved every few seconds. Home shows
  Continue Watching. A show's Play button resumes your episode or starts the
  next one, and when an episode ends the next one starts, even if it's in a
  different torrent.

```
 phone (web app) ──Wi-Fi──▶ CouchCast server ──▶ qBittorrent (downloads in order)
                                   │
                                   └──▶ mpv, full screen on the TV
                                        (reads the file through CouchCast's stream,
                                         which waits for each piece to arrive)
```

## Set up on the ROG Ally

1. On the Ally, open **PowerShell** (Start menu → type `powershell`) and paste:
   ```powershell
   irm https://raw.githubusercontent.com/mgillezeau/couchcast/main/windows/get.ps1 | iex
   ```
2. Answer **Y** to "Install?", then **Yes** to the Windows permission prompt.
   It takes a few minutes.
3. The TV shows CouchCast with a QR code. Scan it with your phone and choose
   **Add to Home Screen**.

That's it. Running the same line again later updates CouchCast and keeps your
settings.

What the installer does: installs Python, qBittorrent and mpv; saves videos to
your microSD card if one is inserted (otherwise `Videos\CouchCast`); sets your
home Wi-Fi to *Private* and opens CouchCast's port on private networks only;
keeps the Ally awake while plugged in; and starts CouchCast when you sign in.
CouchCast runs qBittorrent with a profile of its own, so a qBittorrent you
already use is never closed or changed, and both can run at once. Its control
panel is only reachable from the Ally itself. (If you're updating from an
older CouchCast that shared your qBittorrent: your downloads are carried over
the first time it starts, without downloading anything again. They're paused
in your qBittorrent straight away and removed from it, files kept, a week
later, so going back to the older CouchCast in that week still works.)

`windows\stop.ps1` stops CouchCast and `windows\start.ps1` starts it again
(in `%LOCALAPPDATA%\CouchCast\app`). Logs are in
`%LOCALAPPDATA%\CouchCast\couchcast.log`.

### Updates
CouchCast looks for a new release a few times a day and installs it by itself
once nothing has played for 20 minutes; downloads carry on while it restarts
(about a minute). The phone app's **Settings** (the gear) shows your version
and has **Update now**. Every update keeps the version before it: if the new
one doesn't start, the old one is put back automatically and the phone says
so. To go back yourself, run `windows\rollback.ps1`. Set `auto = false` under
`[updates]` in `config.toml` to update only when you tap the button.

Releasing (for developers): change `VERSION`, commit, then
`git tag v1.2.3 && git push origin main v1.2.3`. The release appears only if
the tests pass on a clean Windows machine.

### Everything from the phone
After the install you shouldn't need to go back to the PC. In the phone app's
**Settings** (the gear):

- **Audio and subtitles:** your spoken and subtitle languages, when subtitles
  show (whenever available, only for foreign-language audio, or off), and
  their size. Changes apply straight away, even to what's playing.
- **Search sources:** browse Jackett sites, switch them on or off, test them,
  and add websites and feeds from the phone. Sites that need an account are still added in Jackett itself.
- **Restart CouchCast** and **its log**, for when something seems stuck.

### When something's wrong
CouchCast checks itself and says what's wrong in plain words at the top of the
phone app and on the TV: downloads not working, the video player missing, the
download drive unplugged, or space running out. Where it can repair the
problem itself there's a **Fix it** button on the phone. You shouldn't need to
read the log.

### Nice to have
- **Automatic sign-in.** CouchCast starts when Windows signs in, so after a
  reboot it waits at the lock screen until you sign in once.
- **80% charge limit** (Armoury Crate SE → battery settings), since the Ally
  is plugged in all the time.

## Settings (`config.toml`)

See `config.example.toml`. The ones you're most likely to change:

| Setting | What it does |
|---|---|
| `download_dir` | Where videos go |
| `ready_bytes` | How much of the start of a video must be downloaded before it plays (default 40 MB). Raise it if playback stalls early |
| `[search] max_resolution` | Highest resolution **Recommended** will pick (default 1080; 2160 allows 4K) |
| `[[search.sources]]` | Add your own sources: any Torznab feed (Prowlarr, Jackett…), as many as you like. Their results get the same recommendations |
| `[player] extra_args` | Extra mpv options, e.g. `["--hwdec=d3d11va"]` |
| `[metadata]` | Show artwork and episode names come from [TVmaze](https://www.tvmaze.com) (free, no key). Add a free TMDB API key for movie posters and descriptions, or set `enabled = false` to stay offline |

## Search and recommendations

- **Sources:** Search looks in the sources you add; there are none to begin
  with. Add them in the phone app under **Search → Manage sources**.
  - **Jackett** starts automatically on installed Windows copies. In **Search →
    Manage sources → Browse sites**, filter by language and category, then tap
    **Add**. Use the on/off switches to pause individual sites without losing
    their settings. **Test all** checks which sites respond. Search results
    appear as sites answer, with duplicate torrents combined by info hash or link.
    Sites requiring an account are configured on the PC in Jackett.
    If a dashboard password prevents site management, the combined feed can
    still work. Search skips that feed if individual sites are switched off.
  - On first start, CouchCast reuses an existing Jackett installation when
    detected. Otherwise it downloads the official Windows x64 archive from
    GitHub, verifies its SHA-256 checksum, and runs it locally under
    `data_dir/jackett/`. No Windows service or administrator prompt is needed.
    The private dashboard defaults to `http://127.0.0.1:19175`. The Jackett
    version is pinned in `couchcast/managed_jackett.py` and updated through
    CouchCast releases. Removing the Jackett source stops the private process
    until you reconnect it. A failed download retries in the background.
    For a development checkout set `jackett = "managed"` in `[search]` and
    give it a separate `jackett_port` and data directory. Use
    `jackett = "external"` to prevent automatic installation.
  - **A website:** under *Add a source → A website*. Search for anything on
    the site, copy the address of the results page, and put `{query}` where
    your search words were (e.g. `https://example.com/search?q={query}`).
    CouchCast picks up the magnet links from the results page, or from the
    result pages it links to, and reads size and seeders where the page shows
    them. Sites that block automated visitors won't work.
  - **Any Torznab feed** (Prowlarr, …): under *Add a source → Torznab feed*.
    Sources are tested before they're saved. You can also list feeds in
    `config.toml` under `[[search.sources]]`.

  Results are grouped by title (a movie, a season pack, or an episode) and
  every source's results are ranked the same way.
- **How "Recommended" is chosen:** each version gets an estimate of how long
  it takes to start (size, seeders, and your download speed, which CouchCast
  measures from your real downloads) and whether it will play without pausing
  (your speed vs. the video's bitrate). Recommended is the best quality, up to
  `max_resolution`, that plays smoothly. Among near-equal options it takes the
  smaller download. **Faster** and **Best quality** are offered alongside.
  Camera recordings, samples, clips and dead torrents are never recommended.

## Following a show

Open a show in your library and tap **Follow**. From then on CouchCast keeps
an eye on its episode list, and when a new episode has aired it searches your
sources, picks the version it would have recommended had you searched
yourself, and downloads it. Your phone says when it's ready. Home shows what
you follow and when the next episode airs.

It's deliberately modest: only episodes after the last one you have, only
ones that aired in the last two weeks (following a show you're seasons behind
on doesn't download the seasons), and no cinema recordings or season packs.
An episode nobody is sharing yet is looked for again every few hours. It
needs a search source, and the show needs to be matched (artwork showing).

## Freeing up space

The **Downloads** tab shows how full the drive is, and how much of it
CouchCast is using. To delete things from the phone:
- **One episode:** tap it on its show's page → **Delete episode**.
- **A whole show or movie:** **⋯** on its page → **Delete**.
- **A download:** **⋯** on its row in Downloads.

Deleting one episode from a season pack keeps the rest playable even if
nobody is sharing that torrent any more. The title page also warns when a
version won't fit in the free space.

## Good to know

- **Jumping ahead** past what's downloaded pauses playback (the phone shows
  *Buffering*) until the download catches up. Downloads run in order from
  the start; qBittorrent's API has no way to say "fetch this part next".
- Shows and episodes are recognised from file names (`S01E02`, `1x02`,
  `Season 1/02 - Title`, anime-style `Show - 05`). If a show gets the wrong
  artwork, use **⋯ → Fix match** on its page. Samples, `.nfo` files and
  artwork files in torrents are skipped automatically.
- Anyone on your home network can open the remote. There's no login.
- Only download things you have the right to.
- If qBittorrent quits, crashes or stops answering, CouchCast closes its copy,
  repairs its settings and starts it again within about 10 seconds.

## Running on Linux / developing

```bash
sudo apt install qbittorrent-nox mpv
pip install -r requirements.txt
cp config.example.toml config.toml
python -m couchcast                     # phone: http://<ip>:8765  TV: /tv
python -m pytest tests
```
`--headless` runs mpv without video or audio, which is handy for testing.

## Ideas for later
- Turn the Frame on and switch it to the Ally's HDMI input when you hit Play
  (SmartThings API)
- Delete watched downloads automatically after N days
