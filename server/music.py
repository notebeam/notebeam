"""Music analysis helpers: beats, key, chords, melody, quantising, hands."""
from __future__ import annotations

import numpy as np
import librosa

NAMES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NAMES_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
FLAT_KEYS_MAJOR = {5, 10, 3, 8, 1, 6}  # F Bb Eb Ab Db Gb
FLAT_KEYS_MINOR = {2, 7, 0, 5, 10, 3}  # Dm Gm Cm Fm Bbm Ebm


# ---------------------------------------------------------------- beats

def beat_grid(y: np.ndarray, sr: int, duration: float):
    """Return (tempo_bpm, beat_times) covering the whole track, extrapolated at the ends."""
    tempo, frames = librosa.beat.beat_track(y=y, sr=sr, units="frames", tightness=120)
    tempo = float(np.atleast_1d(tempo)[0])
    beats = librosa.frames_to_time(frames, sr=sr)
    if len(beats) < 4:
        period = 60.0 / (tempo or 100.0)
        beats = np.arange(0, duration + period, period)
    period = float(np.median(np.diff(beats)))
    # Keep the beat tracker in a sane range for sheet music (60-160 bpm).
    bpm = 60.0 / period
    if bpm > 165:
        beats = beats[::2]
        period *= 2
    elif bpm < 55:
        beats = np.sort(np.concatenate([beats, beats[:-1] + np.diff(beats) / 2]))
        period /= 2
    head = []
    t = beats[0] - period
    while t > -period:
        head.append(t)
        t -= period
    tail = []
    t = beats[-1] + period
    while t < duration + 2 * period:
        tail.append(t)
        t += period
    beats = np.concatenate([np.array(head[::-1]), beats, np.array(tail)])
    return 60.0 / period, beats


class BeatMap:
    def __init__(self, beats: np.ndarray):
        self.beats = np.asarray(beats, dtype=float)
        self.idx = np.arange(len(self.beats), dtype=float)

    def to_beat(self, t):
        return np.interp(t, self.beats, self.idx)

    def to_time(self, b):
        b = np.asarray(b, dtype=float)
        out = np.interp(b, self.idx, self.beats)
        period = self.beats[-1] - self.beats[-2]
        over = b > self.idx[-1]
        if np.any(over):
            out = np.where(over, self.beats[-1] + (b - self.idx[-1]) * period, out)
        return out


def choose_meter_and_phase(accent: np.ndarray):
    """accent: per-beat strength. Returns (beats_per_bar, phase)."""
    best = (4, 0, -1e9)
    for bpb, bias in ((4, 1.08), (3, 1.0)):
        for phase in range(bpb):
            sel = accent[phase::bpb]
            if len(sel) == 0:
                continue
            score = (sel.mean() / (accent.mean() + 1e-9)) * bias
            if score > best[2]:
                best = (bpb, phase, score)
    return best[0], best[1]


# ---------------------------------------------------------------- key

MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def detect_key(notes):
    """notes: list of dicts with pitch/start/end. Returns (tonic_pc, 'major'|'minor')."""
    h = np.zeros(12)
    for n in notes:
        h[n["pitch"] % 12] += max(0.05, n["end"] - n["start"])
    if h.sum() == 0:
        return 0, "major"
    best = (-2, 0, "major")
    for tonic in range(12):
        for mode, prof in (("major", MAJOR_PROFILE), ("minor", MINOR_PROFILE)):
            r = np.corrcoef(h, np.roll(prof, tonic))[0, 1]
            if r > best[0]:
                best = (r, tonic, mode)
    return best[1], best[2]


def key_name(tonic: int, mode: str) -> str:
    flat = tonic in (FLAT_KEYS_MAJOR if mode == "major" else FLAT_KEYS_MINOR)
    name = (NAMES_FLAT if flat else NAMES_SHARP)[tonic]
    return f"{name} {mode}"


def uses_flats(tonic: int, mode: str) -> bool:
    return tonic in (FLAT_KEYS_MAJOR if mode == "major" else FLAT_KEYS_MINOR)


def easy_shift(tonic: int, mode: str) -> int:
    """Semitones to move the song into C major / A minor (white keys), nearest direction."""
    target = 0 if mode == "major" else 9
    s = (target - tonic) % 12
    return s - 12 if s > 6 else s


def key_fifths(tonic: int, mode: str) -> int:
    major_tonic = tonic if mode == "major" else (tonic + 3) % 12
    table = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 5: -1, 10: -2, 3: -3, 8: -4, 1: -5}
    return table[major_tonic]


# ---------------------------------------------------------------- chords

def _chord_templates():
    names, temps = [], []
    for root in range(12):
        for q, ivs in (("", (0, 4, 7)), ("m", (0, 3, 7))):
            t = np.zeros(12)
            for i in ivs:
                t[(root + i) % 12] = 1
            t[root] += 0.3
            temps.append(t / np.linalg.norm(t))
            names.append((root, q))
    return names, np.array(temps)


def melody_chroma(mel, bmap: BeatMap, n_beats: int):
    """Per-beat pitch-class weights from the sung melody (the voice is strong evidence for major vs minor)."""
    out = np.zeros((n_beats, 12))
    for n in mel:
        b0, b1 = bmap.to_beat(n["start"]), bmap.to_beat(n["end"])
        for b in range(max(0, int(np.floor(b0))), min(n_beats, int(np.ceil(b1)))):
            ov = min(b1, b + 1) - max(b0, b)
            if ov > 0:
                out[b, n["pitch"] % 12] += ov
    return out


def detect_chords(y: np.ndarray, sr: int, bmap: BeatMap, n_beats: int, change_penalty: float = 0.8, key=None, mel_chroma=None):
    """Chord per beat: triad templates + bass note, z-scored per beat, Viterbi-smoothed.
    Returns list of (root, quality) or None per beat."""
    hop = 2048
    yh = librosa.effects.harmonic(y, margin=2.0)
    chroma = librosa.feature.chroma_cqt(y=yh, sr=sr, hop_length=hop, bins_per_octave=36)
    bass = librosa.feature.chroma_cqt(y=yh, sr=sr, hop_length=hop, fmin=librosa.note_to_hz("C1"), n_octaves=3, bins_per_octave=36)
    n_fr = min(chroma.shape[1], bass.shape[1])
    chroma, bass = chroma[:, :n_fr], bass[:, :n_fr]
    times = librosa.frames_to_time(np.arange(n_fr), sr=sr, hop_length=hop)
    rms = librosa.feature.rms(y=y, hop_length=hop)[0]
    rms = np.pad(rms, (0, max(0, n_fr - len(rms))))[:n_fr]
    loud_floor = np.percentile(rms, 95) * 0.05
    beat_of_frame = np.floor(bmap.to_beat(times)).astype(int)
    names, temps = _chord_templates()
    roots = np.array([r for r, _ in names])
    K = len(names)
    obs = np.zeros((n_beats, K + 1))
    for b in range(n_beats):
        m = beat_of_frame == b
        if not np.any(m) or rms[m].mean() < loud_floor:
            obs[b, :K] = -1.0
            obs[b, K] = 2.5
            continue
        c = chroma[:, m].mean(axis=1)
        c = c / (np.linalg.norm(c) + 1e-9)
        if mel_chroma is not None and mel_chroma[b].sum() > 0:
            mc = mel_chroma[max(0, b - 1):b + 2].sum(axis=0)
            c = c + 0.35 * mc / (np.linalg.norm(mc) + 1e-9)
            c = c / (np.linalg.norm(c) + 1e-9)
        bc = bass[:, m].mean(axis=1)
        bc = bc / (bc.max() + 1e-9)
        sc = temps @ c + 0.12 * bc[roots]
        z = (sc - sc.mean()) / (sc.std() + 1e-9)
        obs[b, :K] = z
        obs[b, K] = -1.0
    # key prior: chords that belong to the song's key get a small boost
    prof = chroma.sum(axis=1)
    best = (-2, 0, "major")
    for t in range(12):
        for mode, pr in (("major", MAJOR_PROFILE), ("minor", MINOR_PROFILE)):
            r = np.corrcoef(prof, np.roll(pr, t))[0, 1]
            if r > best[0]:
                best = (r, t, mode)
    _, tonic, mode = best
    if key is not None:
        tonic, mode = key
    rel = tonic if mode == "major" else (tonic + 3) % 12  # relative major
    diatonic = {((rel + 0) % 12, ""), ((rel + 5) % 12, ""), ((rel + 7) % 12, ""),
                ((rel + 2) % 12, "m"), ((rel + 4) % 12, "m"), ((rel + 9) % 12, "m")}
    for k, nm in enumerate(names):
        if nm in diatonic:
            obs[:, k] += np.where(obs[:, K] > 0, 0, 0.45)
    score = obs[0].copy()
    back = np.zeros((n_beats, K + 1), dtype=int)
    idx = np.arange(K + 1)
    for b in range(1, n_beats):
        bp = int(np.argmax(score))
        cand = score[bp] - change_penalty
        stay = score >= cand
        back[b] = np.where(stay, idx, bp)
        score = np.where(stay, score, cand) + obs[b]
    path = [int(np.argmax(score))]
    for b in range(n_beats - 1, 0, -1):
        path.append(back[b, path[-1]])
    path = path[::-1]
    out = [None if k == K else names[k] for k in path]
    # drop one-beat blips: keep the previous chord
    for i in range(1, n_beats - 1):
        if out[i] != out[i - 1] and out[i] != out[i + 1] and out[i - 1] == out[i + 1]:
            out[i] = out[i - 1]
    return out


def chord_label(root: int, q: str, flats: bool) -> str:
    return (NAMES_FLAT if flats else NAMES_SHARP)[root] + q


# ---------------------------------------------------------------- melody from a vocal stem

def melody_from_f0(f0: np.ndarray, per: np.ndarray, rms: np.ndarray, hop_s: float, onsets: np.ndarray):
    """Turn a pitch track into notes. Returns list of dicts(pitch,start,end)."""
    voiced = (per > 0.42) & (f0 > 0) & (rms > np.percentile(rms, 98) * 0.06)
    midi = np.where(voiced, 69 + 12 * np.log2(np.maximum(f0, 1e-6) / 440.0), np.nan)
    # global tuning offset
    frac = midi[voiced] - np.round(midi[voiced])
    tuning = float(np.median(frac)) if frac.size else 0.0
    midi = midi - tuning
    # median smooth over voiced runs
    sm = midi.copy()
    for i in range(len(midi)):
        w = midi[max(0, i - 3): i + 4]
        w = w[~np.isnan(w)]
        if not np.isnan(midi[i]) and w.size:
            sm[i] = np.median(w)
    onset_frames = set(np.round(onsets / hop_s).astype(int).tolist())
    notes = []
    cur = None  # [start_frame, values]
    pending = 0

    def flush(end_frame):
        nonlocal cur
        if cur is None:
            return
        vals = np.array(cur[1], dtype=float)
        vals = vals[~np.isnan(vals)]
        dur = (end_frame - cur[0]) * hop_s
        if dur >= 0.09 and vals.size:
            notes.append({"pitch": int(np.round(np.median(vals))), "start": cur[0] * hop_s, "end": end_frame * hop_s})
        cur = None

    gap = 0
    for i, v in enumerate(sm):
        if np.isnan(v):
            gap += 1
            if gap >= 3:
                flush(i - gap + 1)
            continue
        gap = 0
        if cur is None:
            cur = [i, [v]]
            pending = 0
            continue
        ref = np.nanmedian(cur[1][-8:])
        if abs(v - ref) > 0.75:
            pending += 1
            if pending >= 4:
                flush(i - pending + 1)
                cur = [i - pending + 1, list(sm[i - pending + 1: i + 1])]
                pending = 0
                continue
        else:
            pending = 0
            if i in onset_frames and (i - cur[0]) * hop_s > 0.15:
                flush(i)
                cur = [i, [v]]
                continue
        cur[1].append(v)
    flush(len(sm))
    return notes, tuning


def fit_octave(notes, lo=60, hi=81):
    """Shift a melody by octaves so most of it sits in a comfortable right-hand range."""
    if not notes:
        return notes
    med = np.median([n["pitch"] for n in notes])
    target = (lo + hi) / 2
    shift = int(np.round((target - med) / 12.0)) * 12
    out = [{**n, "pitch": n["pitch"] + shift} for n in notes]
    # fix octave slips (pitch tracker jumping an octave for one note)
    ps = np.array([n["pitch"] for n in out], dtype=float)
    for i in range(len(out)):
        ctx = np.concatenate([ps[max(0, i - 3): i], ps[i + 1: i + 4]])
        if ctx.size == 0:
            continue
        ref = np.median(ctx)
        while out[i]["pitch"] - ref > 8:
            out[i]["pitch"] -= 12
        while ref - out[i]["pitch"] > 8:
            out[i]["pitch"] += 12
        ps[i] = out[i]["pitch"]
    return out


# ---------------------------------------------------------------- piano helpers

def split_hands(notes):
    """Assign 'R'/'L' to polyphonic piano notes with a moving split point."""
    notes = sorted(notes, key=lambda n: (n["start"], n["pitch"]))
    r_avg, l_avg = 67.0, 50.0
    groups = []
    for n in notes:
        if groups and abs(n["start"] - groups[-1][0]["start"]) < 0.03:
            groups[-1].append(n)
        else:
            groups.append([n])
    out = []
    for g in groups:
        split = (r_avg + l_avg) / 2
        for n in g:
            hand = "R" if n["pitch"] >= split else "L"
            out.append({**n, "hand": hand})
        rs = [n["pitch"] for n in g if n["pitch"] >= split]
        ls = [n["pitch"] for n in g if n["pitch"] < split]
        if rs:
            r_avg = 0.85 * r_avg + 0.15 * np.mean(rs)
        if ls:
            l_avg = 0.85 * l_avg + 0.15 * np.mean(ls)
        if r_avg - l_avg < 10:
            mid = (r_avg + l_avg) / 2
            r_avg, l_avg = mid + 5, mid - 5
    return out


def skyline(notes, min_gap=0.06):
    """Top line melody from polyphonic notes (right hand)."""
    notes = sorted(notes, key=lambda n: (n["start"], -n["pitch"]))
    out = []
    for n in notes:
        if out and n["start"] - out[-1]["start"] < min_gap:
            continue
        if out and out[-1]["end"] > n["start"]:
            out[-1] = {**out[-1], "end": n["start"]}
        out.append(dict(n))
    return [n for n in out if n["end"] - n["start"] > 0.04]


# ---------------------------------------------------------------- quantising

def quantise(notes, bmap: BeatMap, grid: float, monophonic=False):
    """Snap notes to a beat grid. Adds beat/dur (in beats) and snapped times."""
    out = []
    for n in notes:
        b0 = float(np.round(bmap.to_beat(n["start"]) / grid) * grid)
        b1 = float(np.round(bmap.to_beat(n["end"]) / grid) * grid)
        if b1 - b0 < grid:
            b1 = b0 + grid
        out.append({**n, "beat": b0, "dur": b1 - b0})
    out.sort(key=lambda n: (n["beat"], -n["pitch"]))
    # dedupe identical (pitch, beat)
    seen = set()
    ded = []
    for n in out:
        k = (n["pitch"], n["beat"], n.get("hand"))
        if k in seen:
            continue
        seen.add(k)
        ded.append(n)
    out = ded
    if monophonic:
        mono = []
        for n in out:
            if mono and abs(mono[-1]["beat"] - n["beat"]) < 1e-6:
                continue  # keep the higher one (sorted by -pitch)
            if mono and mono[-1]["beat"] + mono[-1]["dur"] > n["beat"]:
                mono[-1]["dur"] = n["beat"] - mono[-1]["beat"]
            mono.append(n)
        out = mono
    for n in out:
        n["start"] = float(bmap.to_time(n["beat"]))
        n["end"] = float(bmap.to_time(n["beat"] + n["dur"]))
    return out


def pianist_arrangement(mel, segs, bpb: int, bpm: float, kind: str = "simple"):
    """A cover the way pop/film pianists play it: the sung tune in the right hand with a harmony note
    under long notes, and a rolling left hand per chord (low root, then fifth + octave, then the tenth).
    mel: quantised melody (beat/dur/pitch). segs: (start_beat, end_beat, (root, quality)) broken at bar lines.
    Returns notes with beat/dur/pitch/hand/vel (times are added by the caller)."""
    out = []
    step = 0.5 if bpm < 72 else 1.0  # slow songs roll in eighths
    if kind == "compound":
        step = 1 / 3  # 6/8 and 12/8: the left hand rolls in eighths, three to a beat
    for s, e, (root, q) in segs:
        third = 3 if q == "m" else 4
        r = 40 + (root - 40) % 12  # low root between E2 and D#3
        pattern = [[r], [r + 7, r + 12], [r + 12 + third], [r + 7, r + 12]]
        if bpb == 3:
            pattern = [[r], [r + 7, r + 12], [r + 12 + third]]
        if kind == "compound":
            pattern = [[r], [r + 7], [r + 12], [r + 12 + third], [r + 12], [r + 7]]
        elif e - s <= 2 * step + 1e-6:
            pattern = [[r], [r + 7, r + 12]]
        i, t = 0, s
        while t < e - 1e-6:
            d = min(step, e - t)
            for p in pattern[i % len(pattern)]:
                dur = (e - t) if i == 0 else d  # the bass note rings through the chord, like a pedal
                out.append({"pitch": p, "beat": t, "dur": dur, "hand": "L", "vel": 62 if i == 0 else 52})
            i += 1
            t += d
    chord_at = []
    for s, e, c in segs:
        chord_at.append((s, e, c))

    def chord_for(b):
        for s, e, c in chord_at:
            if s - 1e-6 <= b < e:
                return c
        return None

    last_end = -1.0
    for n in mel:
        out.append({**n, "hand": "R", "vel": 92})
        c = chord_for(n["beat"])
        # a harmony note under the tune on longer notes that start a chord or a strong beat
        strong = abs(n["beat"] - round(n["beat"])) < 1e-6 and (round(n["beat"]) % 2 == 0 or any(abs(n["beat"] - s) < 1e-6 for s, _, _ in chord_at))
        if c and n["dur"] >= 1.0 and strong and n["beat"] >= last_end:
            root, q = c
            tones = {root % 12, (root + (3 if q == "m" else 4)) % 12, (root + 7) % 12}
            for gap in (3, 4, 5, 8, 9):  # a third, fourth or sixth below sounds sweet
                h = n["pitch"] - gap
                if h % 12 in tones and h >= 57:
                    out.append({"pitch": h, "beat": n["beat"], "dur": n["dur"], "hand": "R", "vel": 64})
                    last_end = n["beat"] + n["dur"]
                    break
    # where nobody sings (intros, gaps), the right hand plays the chord so the cover never goes empty
    sung = [(n["beat"], n["beat"] + n["dur"]) for n in mel]
    for s, e, (root, q) in segs:
        if any(a < e and b > s for a, b in sung):
            continue
        base = 60 + (root - 60) % 12
        for iv in (0, 3 if q == "m" else 4, 7):
            out.append({"pitch": base + iv, "beat": s, "dur": e - s, "hand": "R", "vel": 58})
    return out


def clean_glides(mel, max_len=0.16, max_step=2):
    """Singers slide between notes; the pitch tracker writes those slides down as tiny extra notes,
    which sound like wrong notes on a piano. Fold a very short note into the note before it when it
    sits between two different pitches and is only a step away from where the voice came from."""
    mel = sorted(mel, key=lambda n: n["start"])
    out = []
    for i, n in enumerate(mel):
        prev = out[-1] if out else None
        nxt = mel[i + 1] if i + 1 < len(mel) else None
        short = n["end"] - n["start"] <= max_len
        if (prev and nxt and short and n["pitch"] != prev["pitch"] and n["pitch"] != nxt["pitch"]
                and abs(n["pitch"] - prev["pitch"]) <= max_step and n["start"] - prev["end"] < 0.08):
            prev["end"] = n["end"]
            continue
        out.append({**n})
    return out
