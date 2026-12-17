# HumAlong

A Windows desktop app for singing along.

Drop a song, or play one in Spotify / YouTube, and sing along. The lyrics scroll with the
music, and a floating bar shows the previous, current and next line on top of every window.

## Install

1. Download **HumAlong-Setup-x.y.z.exe** from the [Releases page](https://github.com/MohamedAzri20/HumAlong/releases/latest).
2. Run it. Windows may say *"Windows protected your PC"* because the installer isn't code-signed
   (certificates cost money every year). Click **More info → Run anyway**.
3. Open **HumAlong** from the Start menu.

No admin rights are needed. Settings and saved lyrics are kept in `%APPDATA%\HumAlong`.

**Updates:** HumAlong checks for a new version once a day and shows **⬆ Update** when one is out.
One click downloads it, installs it and reopens the app. You can also use **ⓘ → Check for updates**.

**NVIDIA graphics card?** The first time Whisper has to write lyrics, HumAlong offers a free
GPU pack (about 1.3 GB, once). Whisper is many times faster with it. Without it, everything
still works on the CPU, just slower. Whisper's own model (about 1.6 GB) also downloads on first use.

### Run from source instead

Needs Python 3.13. Double-click **setup.bat** (answer **y** for the NVIDIA GPU), then open
HumAlong from the Desktop or Start menu. `run-debug.bat` starts it with a console window.

## Using it

| To do this | Do this |
|---|---|
| Sing along to a file | Drop it on the window (or **📂 Open song**, Ctrl+O). Space = play/pause |
| Sing along to Spotify or YouTube | Press **🎧 Follow**, then play the song as usual |
| Sing along to a song playing around you (radio, TV, party) or in any app | Press **🎤 Listen**. The arrow next to it picks the microphone or the PC's own sound. With a free [AudD](https://dashboard.audd.io/) key it names the song and you can sing ahead; without one it shows live captions |
| See Tamil, Hindi, Japanese, Korean… in English letters | **Aa English letters** |
| Lyrics too late / too early | **◀ Earlier** / **Later ▶**, or Ctrl+Alt+[ and Ctrl+Alt+] from any app. Saved per song |
| Music visualizer | **〰** turns moving bars on or off (in the window and under the words in the floating bar; right-click the bar to hide them there) |
| Show / hide the floating bar | **🪟 Bar**, or Ctrl+Alt+L. Drag it anywhere; scroll on it to resize text; right-click for more |
| Wrong song's lyrics | **🔎 Search** and type `Artist - Song` |
| No lyrics found for a file | HumAlong lets Whisper write them automatically. **✍ Whisper** forces it |
| No lyrics anywhere (new, unreleased or AI-made songs) in 🎧 Follow or 🎤 Listen | HumAlong shows the words a moment after they're sung (live captions, on your PC). In 🎧 Follow, a song heard from start to end is remembered, so next time its lyrics are there ahead of time |
| You have the lyrics but no timing (e.g. from an AI song's page) | **📋 Paste**. With a file, Whisper times every line right away; with Spotify / YouTube / 🎤 Listen, lines get their times as they're sung and are remembered |
| YouTube lyrics early or late | Automatic: HumAlong listens for a few seconds and lines them up (video intros). **🎯 Sync** does it on demand |
| Fix lyrics by hand | **📝 Edit** saves a `.lrc` next to the song and opens it. That file always wins |
| Jump to a line | Click it (files only) |

## Where lyrics come from (in order)

1. A `.lrc` file with the same name next to the song
2. HumAlong's own cache (`data\cache`), so each song is only looked up once
3. [LRCLIB](https://lrclib.net), a free open lyrics database (needs internet)
4. Whisper, listening to the song itself (dropped files only, works offline)

## Good to know

- Whisper can mishear words, especially in fast or heavily mixed songs. Fix them with **📝 Edit**.
- YouTube videos often have intros, so the timing can be off. Use **Earlier / Later** once and it's remembered.
- English letters for Tamil use casual Tanglish spelling (kaadhal, nenjam). Japanese kanji can occasionally be read wrong.
- Live captions, 🎯 Sync and auto-sync listen to the sound locally with Whisper; nothing is uploaded.
- 🎤 Listen only records when you press it. The 10-second clip goes to AudD to be recognised and is not kept.
- Lyrics are for your own use. Don't share or publish them.

## Files

| File | What it does |
|---|---|
| `app.py` | Main window, player, follow mode, glue |
| `lookup.py` | Tags, title clean-up, LRCLIB search, cache |
| `lrc.py` | Reads and writes `.lrc` lyrics |
| `transcriber.py` | Whisper (GPU first, CPU fallback) |
| `romanize.py` | Original → English letters, offline |
| `nowplaying.py` | Reads what Spotify / YouTube is playing from Windows |
| `floating_bar.py` | The always-on-top three-line bar |
| `win_hotkeys.py` | Global hotkeys |
| `paths.py` | Where settings and lyrics are stored, version number |
| `live.py` | Live listening with Whisper (captions, timing pasted lyrics, auto-sync) |
| `align.py` | Matches what was heard to lyric lines |
| `visualizer.py` | Music visualizer bars |
| `live_modes.py` | Captions / paste / sync in the main window |
| `listen.py` | 🎤 Listen: records a short clip and asks AudD which song and where in it |
| `updater.py` | Checks GitHub for a newer release and installs it |
| `gpu_pack.py` | Optional NVIDIA GPU pack download for the installed app |
| `packaging/` | PyInstaller and Inno Setup scripts; GitHub builds the installer on every `v*` tag |

## Licence

MIT, see `LICENSE`. Lyrics come from LRCLIB or your own files and are not part of this project.
