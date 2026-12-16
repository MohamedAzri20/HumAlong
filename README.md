# HumAlong

A Windows desktop app for singing along.

Drop a song, or play one in Spotify / YouTube, and sing along. The lyrics scroll with the
music, and a floating bar shows the previous, current and next line on top of every window.

## Setup (once)

1. Double-click **setup.bat**. Answer **y** when it asks about the NVIDIA GPU.
2. Open **HumAlong** from the Desktop or Start menu.

The first time Whisper has to write lyrics for a song, it downloads its model (about 1.6 GB, once).

## Using it

| To do this | Do this |
|---|---|
| Sing along to a file | Drop it on the window (or **📂 Open song**, Ctrl+O). Space = play/pause |
| Sing along to Spotify or YouTube | Press **🎧 Follow Spotify / YouTube**, then play the song as usual |
| See Tamil, Hindi, Japanese, Korean… in English letters | **Aa English letters** |
| Lyrics too late / too early | **◀ Earlier** / **Later ▶**, or Ctrl+Alt+[ and Ctrl+Alt+] from any app. Saved per song |
| Show / hide the floating bar | **🪟 Floating bar**, or Ctrl+Alt+L. Drag it anywhere; scroll on it to resize text; right-click for more |
| Wrong song's lyrics | **🔎 Wrong lyrics?** and type `Artist - Song` |
| No lyrics found for a file | HumAlong lets Whisper write them automatically. **✍ Write from song** forces it |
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
- Lyrics are for your own use. Don't share or publish them.
- `run-debug.bat` starts it with a console window if something goes wrong.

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

## Licence

MIT, see `LICENSE`. Lyrics come from LRCLIB or your own files and are not part of this project.
