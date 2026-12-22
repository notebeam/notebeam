# Notebeam

**Paste a song. Play it.** Notebeam turns any music video into piano notes a beginner can follow: falling notes to play along with, sheet music, letter notes, and a piano version of the song to listen to.

Live (when the host Mac is awake): **https://notebeam.github.io**

![Home](docs/home.png)

| Play along | Sheet music | On a phone |
|---|---|---|
| ![Play-along](docs/play.png) | ![Sheet music](docs/sheet.png) | ![Phone](docs/phone.png) |

---

## The problem

Kids and teens (10–20) learning piano want to play the songs they actually listen to. The usual path is a YouTube tutorial: if one exists for that song, if it's at their level, if they can follow someone else's hands at full speed. For a new song or a regional hit (a Tamil film song, say) there often isn't one.

**Job to be done:** "I just heard a song I love. Let me play it on my keyboard tonight."

## What it does

1. Paste a YouTube, TikTok or Instagram link, or drop a video file.
2. In under a minute it finds the tune, the chords and the beat.
3. You get the full song (both hands) in three ways to read it:

- **Play-along**: falling notes onto a keyboard. Tap the on-screen keys or plug in a MIDI keyboard; it scores you and gives stars. *Wait for me* pauses until you hit the right key.
- **Sheet music and letter notes**: the whole song on one scrolling page; one tap downloads the sheet music as a crisp A4 PDF (made on the server, so it works on iPhone, Android and in-app browsers).
- **Who's playing?**: kids sharing a phone or iPad each get their own songs and stars. A private link moves your songs to another device.
- **Piano version**: hear the song played on a grand piano (by default), or switch to the original audio.
- Speed control, section loop, transpose, one-tap feedback. No account needed.

## Product decisions and trade-offs

| Decision | Why | Cost I accepted |
|---|---|---|
| Play-along first, sheet music second | Most 10–20 beginners can't read notation yet; falling notes are what they already know from tutorials and games | Sheet music still has to be right, so it gets the same notes |
| One version of the notes (the full song), not Easy / Medium / Full | In the kid test the three levels confused them more than they helped | Beginners get no simpler version; *Key & hands* (one hand, white keys) and *Speed* are the way in |
| Plain sheet music by default; letter names are a switch | Kids who read music found letters under the notes cluttered; the ones who need letters turn them on once and it remembers | One extra tap for letter readers |
| Piano version plays by default, not the original | First review: the original band doesn't show you *what your hands should play*; the piano version does | A synthesized piano is judged harshly. I invested in making it sound played (pedal, phrasing, room) |
| No accounts; songs and stars live on the device, per player | Kids' privacy, zero sign-up friction. Kid test: everyone on the one link could see what others had made, so that list is gone | Clearing the browser clears your list |
| Moving songs uses a link whose data sits after the `#` | That part of a link is never sent to any server, so moving devices needs no account and stores nothing about the kid | Anyone given the link sees that song list, so it says "send it to yourself" |
| The sheet-music PDF is made on the server, and the button is a plain link | Kid test: building the PDF in the phone's browser failed on phones (blocked saves, in-app browsers, memory). A plain link to a file is the most reliable thing a phone can do | The Mac does the work (under 1 s a song, then cached) |
| Feedback is one tap (three faces) plus an optional line; emails and phone numbers are stripped automatically | It's the only feedback a 12-year-old will give | Thin signal per reply |
| **$0 budget**: runs on one Mac, reached through a free Cloudflare tunnel, with a fixed GitHub Pages address that redirects to it. A watchdog restarts things and updates the address | Free was a hard constraint | Offline when the Mac sleeps (visitors see a "napping" page); one song processes at a time |

## Measuring note accuracy (not just eyeballing it)

"Are the notes right?" is the whole product, so I built a benchmark instead of trusting my ears.

- **Answer key:** 10 human piano tutorials on YouTube for 5 songs (English pop and Tamil film songs), transcribed note by note.
- **Score:** what share of the pianists' tune Notebeam gets, in order. It allows for tutorials in a different key or tempo, or that skip sections.
- **Calibration:** random notes score about 50%. **Two human tutorials of the same song agree only about 71%**, because each pianist simplifies differently. That gap is the realistic ceiling, and it stopped me from chasing noise.

| Change | Result | Kept? |
|---|---|---|
| Switched note detection to Spotify's Basic Pitch (it splits repeated syllables that the old method merged) | Easy-level tune match **74% → 77%** across all 8 scoring variants; processing **about 2× faster** | ✅ |
| Much bigger pitch model (CREPE full) | Same score, 10× slower. Pitch wasn't the bottleneck, cutting pitch into notes was | ❌ |
| About 20 tuning tweaks to the old method | ±1–2 points, inside the noise | ❌ |
| Piano sound: pedal on chord changes, legato tune, beat accents, softer left hand, small room | Closer to a real pianist's recording of the same song (chroma similarity 0.834 → 0.858) | ✅ |
| Brighter piano EQ | Scored worse | ❌ |

**Speed** (4½-minute song): processing went from 40–50 s to **about 20 s**, and paste-to-finished is **45 s** including the download. Profiling showed the singing-to-notes step was 60% of the time, so that's where the work went.

## Testing

- During development, headless-browser checks (about 30 steps) ran on 4 screen sizes (desktop, iPad, iPhone, Android): every level and view renders, nothing is cut off, play-along scoring works, downloads work, and there are no console errors.
- **User test with kids:** planned (2–3 kids aged 10–16, a 15-minute task-based session). Results will be added here.

## What's next (honest list)

1. **Note accuracy is still the gap.** About 77% vs a ~71% human-to-human ceiling sounds fine, but kids notice every wrong note. Next lever: a model trained specifically on singing-to-notes.
2. **Hosting:** move off a single Mac if usage justifies a small monthly cost.
3. **Validate with real kids** before adding any features.

## How it was built

- **Product (problem, audience, decisions, testing, feedback loop):** S.
- **Code:** written by [Claude Code](https://claude.com/claude-code), Anthropic's AI coding agent, working under S's direction. I'm sharing this openly: the interesting part of this project is the product judgment and the measurement, not hand-written code.

**How it works:** yt-dlp fetches the video → Demucs splits the voice from the band → Basic Pitch finds the sung notes → librosa finds the beat, key and chords → Python writes the three levels and the arrangement → a FastAPI server sends JSON to a plain-JavaScript front end (canvas play-along, OpenSheetMusicDisplay for sheet music, Tone.js plus the Salamander Grand Piano samples for sound). Piano videos skip the singing step and use Transkun piano transcription.

### Run it yourself (macOS)

```sh
brew install ffmpeg deno
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install --no-deps basic-pitch
./start.sh          # http://localhost:8765
```

## Credits

[Salamander Grand Piano](https://archive.org/details/SalamanderGrandPianoV3) samples by Alexander Holm (CC BY 3.0) · [Tone.js](https://tonejs.github.io) (MIT) · [OpenSheetMusicDisplay](https://opensheetmusicdisplay.org) (BSD-3) · [Demucs](https://github.com/facebookresearch/demucs) (MIT) · [Basic Pitch](https://github.com/spotify/basic-pitch) (Apache 2.0) · [Transkun](https://github.com/Yujia-Yan/Transkun) · [torchcrepe](https://github.com/maxrmorrison/torchcrepe) (MIT) · [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense) · Bricolage Grotesque and DM Sans fonts (OFL).

Notebeam is for personal practice. Songs belong to their owners, and no audio or video is stored in this repository.
