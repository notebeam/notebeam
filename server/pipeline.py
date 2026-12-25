"""Video/audio in -> piano arrangements out."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import librosa
import soundfile as sf
import torch

if not hasattr(torch.jit, "script"):  # torch 2.16 dropped torch.jit.script; transkun still decorates with it
    torch.jit.script = lambda f=None, *a, **k: f

from . import music as M
from . import notation as N
from . import rhythm as R

MAX_SECONDS = float(os.environ.get("KEYNOTES_MAX_SECONDS", 420))
DEVICE = os.environ.get("KEYNOTES_DEVICE") or ("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")

_models = {}


def _log(*a):
    print("[pipeline]", *a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- models (lazy, cached)

def _demucs():
    if "demucs" not in _models:
        from demucs.pretrained import get_model
        m = get_model("htdemucs")
        m.eval()
        _models["demucs"] = m
    return _models["demucs"]


def _transkun():
    if "transkun" not in _models:
        import moduleconf
        import transkun
        base = Path(transkun.__file__).parent / "pretrained"
        conf = moduleconf.parseFromFile(str(base / "2.0.conf"))
        Model = conf["Model"].module.TransKun
        model = Model(conf=conf["Model"].config)
        ckpt = torch.load(str(base / "2.0.pt"), map_location="cpu", weights_only=False)
        model.load_state_dict(ckpt.get("best_state_dict", ckpt.get("state_dict")), strict=False)
        model.eval()
        _models["transkun"] = model
    return _models["transkun"]


def extract_audio(src: Path, dst: Path):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-t", str(MAX_SECONDS), "-vn", "-ac", "2", "-ar", "44100", str(dst)], check=True)


def separate(wav: Path, outdir: Path):
    from demucs.apply import apply_model
    model = _demucs()
    y, sr = sf.read(str(wav), always_2d=True)
    x = torch.tensor(y.T, dtype=torch.float32)
    ref = x.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    dev = DEVICE
    with torch.no_grad():
        out = apply_model(model, ((x - mean) / std)[None], device=dev, split=True, overlap=0.1, progress=False)[0]
    out = out * std + mean
    srcs = dict(zip(model.sources, out))
    vocals = srcs["vocals"].numpy()
    rest = sum(v for k, v in srcs.items() if k != "vocals").numpy()
    return vocals.mean(0), rest.mean(0), sr


def transcribe_piano(wav: Path):
    model = _transkun()
    audio, fs = sf.read(str(wav), dtype="float32", always_2d=True)
    if fs != model.fs:
        import soxr
        audio = soxr.resample(audio, fs, model.fs)
    x = torch.from_numpy(audio)
    with torch.no_grad():
        notes = model.transcribe(x, discardSecondHalf=False)
    out = []
    for n in notes:
        if n.pitch < 21 or n.pitch > 108:
            continue  # pedal events etc.
        out.append({"pitch": int(n.pitch), "start": float(n.start), "end": float(n.end), "vel": int(n.velocity)})
    return out


_BP = None


def _basic_pitch():
    global _BP
    if _BP is None:
        from basic_pitch.inference import Model
        from basic_pitch import ICASSP_2022_MODEL_PATH
        _BP = Model(str(Path(ICASSP_2022_MODEL_PATH).parent / "nmp.onnx"))
    return _BP


def sung_notes(vocals: np.ndarray, sr: int, workdir: Path):
    """The sung tune as notes, using Spotify's Basic Pitch note model on the separated voice.
    Tested against 10 piano tutorials of 5 songs: matches the tutorials better than the old
    pitch-curve method (it splits repeated syllables properly) and runs about 5x faster."""
    from basic_pitch.inference import predict
    wav = workdir / "vocals_bp.wav"
    sf.write(str(wav), vocals.astype(np.float32), sr)
    try:
        _, _, ev = predict(str(wav), _basic_pitch(), onset_threshold=0.6, frame_threshold=0.35,
                           minimum_note_length=80, minimum_frequency=80, maximum_frequency=1100, melodia_trick=True)
    finally:
        wav.unlink(missing_ok=True)
    notes = sorted(({"pitch": int(p), "start": float(a), "end": float(b), "amp": float(am)} for a, b, p, am, _ in ev),
                   key=lambda n: n["start"])
    out = []  # one note at a time: when two overlap keep the stronger one
    for n in notes:
        if out and n["start"] < out[-1]["end"] - 0.03:
            if n["amp"] * (n["end"] - n["start"]) > out[-1]["amp"] * (out[-1]["end"] - out[-1]["start"]):
                out[-1] = n
            continue
        out.append(n)
    return [{"pitch": n["pitch"], "start": n["start"], "end": n["end"]} for n in out], 0.0


def vocal_melody(vocals: np.ndarray, sr: int):
    """Sung melody. The pitch model only runs where someone is actually singing (and at 20 ms steps),
    which makes this step about 3x faster than running it over the whole song."""
    import torchcrepe
    y16 = librosa.resample(vocals.astype(np.float32), orig_sr=sr, target_sr=16000)
    hop = int(os.environ.get('NB_HOP', 160))
    n_fr = 1 + len(y16) // hop
    rms = librosa.feature.rms(y=y16, frame_length=640, hop_length=hop, center=True)[0][:n_fr]
    if len(rms) < n_fr:
        rms = np.pad(rms, (0, n_fr - len(rms)))
    loud = rms > max(1e-4, np.percentile(rms, 95) * 0.06)
    # grow the singing regions a little so note starts and ends are kept
    loud = np.convolve(loud.astype(float), np.ones(15), mode="same") > 0
    f0 = np.full(n_fr, np.nan, dtype=np.float32)
    per = np.zeros(n_fr, dtype=np.float32)
    idx = np.flatnonzero(np.diff(np.concatenate([[0], loud.astype(int), [0]])))
    for a, b in zip(idx[::2], idx[1::2]):
        seg = y16[a * hop: min(len(y16), b * hop + hop)]
        if len(seg) < 1024:
            continue
        f, p = torchcrepe.predict(torch.tensor(seg)[None], 16000, hop_length=hop, fmin=65, fmax=1100, model="tiny",
                                  batch_size=2048, device="cpu", return_periodicity=True,
                                  decoder=torchcrepe.decode.weighted_argmax)
        f, p = f[0].numpy(), p[0].numpy()
        m = min(len(f), n_fr - a)
        f0[a:a + m], per[a:a + m] = f[:m], p[:m]
    f0 = np.where(np.isnan(f0), 100.0, f0)
    onsets = librosa.onset.onset_detect(y=y16, sr=16000, hop_length=hop, units="time", backtrack=False)
    notes, tuning = M.melody_from_f0(f0, per, rms, hop / 16000, onsets)
    return notes, tuning


def _bar_origin(levels, bmap, bpb, phase):
    first = min((n["beat"] for lv in levels.values() for n in lv), default=phase)
    origin = phase + bpb * np.floor((first - phase) / bpb)
    return float(origin)


def _accent(onset_times, onset_strength, bmap, n_beats):
    acc = np.zeros(n_beats)
    b = np.round(bmap.to_beat(onset_times)).astype(int)
    for i, s in zip(b, onset_strength):
        if 0 <= i < n_beats:
            acc[i] += s
    return acc


def process(src: Path, workdir: Path, kind: str = "auto", title: str = "Untitled", progress=lambda p, msg: None):
    t0 = time.time()
    workdir.mkdir(parents=True, exist_ok=True)
    wav = workdir / "audio.wav"
    progress(0.04, "Listening to the video")
    extract_audio(src, wav)
    y, sr = sf.read(str(wav), always_2d=True)
    mono = y.mean(1).astype(np.float32)
    duration = len(mono) / sr
    if duration < 3:
        raise ValueError("That clip is too short. Try something longer than 3 seconds.")
    y22 = librosa.resample(mono, orig_sr=sr, target_sr=22050)

    progress(0.10, "Finding the beat")
    _, tracked = M.beat_grid(y22, 22050, duration)

    vocals = accomp = None
    if kind in ("auto", "song"):
        progress(0.16, "Separating the voice from the music")
        vocals, accomp, _ = separate(wav, workdir)
        v_rms = float(np.sqrt(np.mean(vocals ** 2)))
        a_rms = float(np.sqrt(np.mean(accomp ** 2))) + 1e-9
        ratio = v_rms / a_rms
        _log(f"vocal ratio {ratio:.3f}")
        if kind == "auto":
            kind = "song" if ratio > 0.18 else "piano"

    levels = {}
    if kind == "piano":
        progress(0.40, "Writing down every piano note")
        raw = transcribe_piano(wav)
        if not raw:
            raise ValueError("I couldn't hear any piano notes in that video.")
        raw = M.split_hands(raw)
        progress(0.70, "Working out the rhythm")
        times = np.array([n["start"] for n in raw])
        w = np.array([0.4 + n.get("vel", 80) / 127 for n in raw])
        low = R.bass_weights(raw)
        beats, meter, bpm = R.find_meter(tracked, duration, times, w, low, log=_log)
        bmap = M.BeatMap(beats)
        period = 60.0 / bpm
        phase = R.downbeat_phase(times, low, beats, meter.bpb)
        full = R.quantise_notes(raw, bmap, meter, period)
        progress(0.80, "Making easy and medium versions")
        mel = M.skyline([n for n in raw if n["hand"] == "R"])
        mel = [{**n, "hand": "R"} for n in mel]
        bass = M.skyline([{**n, "pitch": -n["pitch"]} for n in raw if n["hand"] == "L"], min_gap=0.2)
        bass = [{**n, "pitch": -n["pitch"], "hand": "L"} for n in bass]
        coarse = 4 if meter.kind == "compound" else 6
        levels["full"] = full
        levels["easy"] = R.quantise_notes(mel, bmap, meter, period, max_level=coarse, mono=True)
        med_bass, last_beat = [], -1
        for n in R.quantise_notes(bass, bmap, meter, period, max_level=12, mono=True):
            if n["beat"] != last_beat:
                med_bass.append(n)
                last_beat = n["beat"]
        levels["medium"] = levels["easy"] + [{**n} for n in med_bass]
        n_beats = len(beats)
        chords_per_beat = [None] * n_beats
        all_for_key = full
    else:
        progress(0.42, "Finding the melody in the singing")
        try:
            mel, tuning = sung_notes(vocals, sr, workdir)
            if len(mel) < 8:
                raise ValueError("too few notes")
        except Exception as e:
            _log("basic pitch failed, using the pitch-curve method:", repr(e))
            mel, tuning = vocal_melody(vocals, sr)
        if len(mel) < 4:
            raise ValueError("I couldn't find a sung melody. If it's piano music, choose \"Piano playing\" and try again.")
        mel = M.fit_octave(mel)
        mel = [{**n, "hand": "R"} for n in mel]
        progress(0.55, "Working out the rhythm")
        acc22 = librosa.resample(accomp.astype(np.float32), orig_sr=sr, target_sr=22050)
        env = librosa.onset.onset_strength(y=acc22, sr=22050)
        env_low = librosa.onset.onset_strength(y=acc22, sr=22050, fmax=200, n_mels=32)
        pk = librosa.util.peak_pick(env, pre_max=3, post_max=3, pre_avg=5, post_avg=5, delta=0.25 * float(env.std()), wait=3)
        et = librosa.frames_to_time(pk, sr=22050)
        ew = env[pk] / (env.max() + 1e-9)
        lw = env_low[np.minimum(pk, len(env_low) - 1)] / (env_low.max() + 1e-9)
        mt = np.array([n["start"] for n in mel])
        times = np.concatenate([et, mt])
        w = np.concatenate([ew, np.full(len(mt), 0.5)])
        low = np.concatenate([lw, np.full(len(mt), 0.1)])
        beats, meter, bpm = R.find_meter(tracked, duration, times, w, low, four_bias=0.3, log=_log)
        bmap = M.BeatMap(beats)
        period = 60.0 / bpm
        n_beats = len(beats)
        phase = R.downbeat_phase(times, low, beats, meter.bpb)
        progress(0.62, "Working out the chords")
        key_hint = M.detect_key(mel)
        chords_per_beat = M.detect_chords(acc22, 22050, bmap, n_beats, key=key_hint,
                                          mel_chroma=M.melody_chroma(mel, bmap, n_beats))
        progress(0.80, "Arranging it like a pianist would")
        coarse = 4 if meter.kind == "compound" else 6
        levels["easy"] = R.quantise_notes(mel, bmap, meter, period, max_level=coarse, mono=True, sung=True)
        mel_full = R.quantise_notes(mel, bmap, meter, period, mono=True, sung=True)
        all_for_key = mel

    bpb = meter.bpb
    tonic, mode = M.detect_key(all_for_key)
    flats = M.uses_flats(tonic, mode)

    # chord segments (start beat, label)
    chord_list = []
    prev = "__"
    for i, c in enumerate(chords_per_beat):
        lab = None if c is None else M.chord_label(c[0], c[1], flats)
        if lab != prev:
            if lab is not None:
                chord_list.append((float(i), lab, c))
            prev = lab
    if kind == "song":
        # medium: melody + a held chord (root position triad in the left hand) at each chord change / bar start
        med_lh = []
        segs = []
        for j, (b, lab, c) in enumerate(chord_list):
            end = chord_list[j + 1][0] if j + 1 < len(chord_list) else float(n_beats)
            # break long chords at bar lines
            s = b
            while s < end:
                bar_end = phase + bpb * (np.floor((s - phase) / bpb) + 1)
                e = min(end, bar_end)
                segs.append((s, e, c))
                s = e
        for s, e, c in segs:
            root, q = c
            base = 48 + root  # C3..B3
            if base > 55:
                base -= 12
            for iv in (0, 7):
                med_lh.append({"pitch": base + iv, "beat": s, "dur": e - s, "hand": "L", "vel": 60})
            third = 3 if q == "m" else 4
            med_lh.append({"pitch": base + third, "beat": s, "dur": e - s, "hand": "L", "vel": 60})
        for n in med_lh:
            n["start"] = float(bmap.to_time(n["beat"]))
            n["end"] = float(bmap.to_time(n["beat"] + n["dur"]))
        levels["medium"] = levels["easy"] + med_lh
        full = M.pianist_arrangement(mel_full, segs, int(bpb), bpm, meter.kind)
        for n in full:
            n["start"] = float(bmap.to_time(n["beat"]))
            n["end"] = float(bmap.to_time(n["beat"] + n["dur"]))
        levels["full"] = full

    origin = _bar_origin(levels, bmap, bpb, phase)
    chords_out = [{"beat": b, "time": float(bmap.to_time(b)), "label": lab, "root": c[0], "quality": c[1]} for b, lab, c in chord_list]

    for lv in levels.values():
        lv.sort(key=lambda n: (n["beat"], n["pitch"]))
        for n in lv:
            n["vel"] = int(n.get("vel", 80))
            n.pop("_", None)

    result = {
        "title": title,
        "kind": kind,
        "duration": duration,
        "bpm": round(bpm, 1),
        "beatsPerBar": int(bpb),
        "meter": meter.as_dict(),
        "pickup": N.pickup_beats(levels["full"], origin, bpb),
        "origin": origin,
        "beats": [round(float(b), 4) for b in beats],
        "key": {"tonic": int(tonic), "mode": mode, "name": M.key_name(tonic, mode), "flats": bool(flats),
                "easyShift": int(M.easy_shift(tonic, mode)), "fifths": int(M.key_fifths(tonic, mode))},
        "chords": chords_out,
        "levels": {k: [{"p": n["pitch"], "s": round(n["start"], 4), "e": round(n["end"], 4), "b": n["beat"], "d": n["dur"],
                        "h": n.get("hand", "R"), "v": n["vel"]} for n in v] for k, v in levels.items()},
        "seconds": round(time.time() - t0, 1),
    }
    (workdir / "result.json").write_text(json.dumps(result))
    progress(1.0, "Done")
    _log(f"done in {result['seconds']}s kind={kind} key={result['key']['name']} bpm={bpm:.1f} bpb={bpb}")
    return result


def render_files(result: dict, level: str, shift: int, letters: bool, kind: str):
    """Build MusicXML or MIDI for one level, transposed by shift semitones."""
    notes = [{"pitch": n["p"] + shift, "beat": n["b"], "dur": n["d"], "hand": n["h"], "start": n["s"], "end": n["e"], "vel": n["v"]}
             for n in result["levels"][level]]
    tonic = (result["key"]["tonic"] + shift) % 12
    mode = result["key"]["mode"]
    flats = M.uses_flats(tonic, mode)
    fifths = M.key_fifths(tonic, mode)
    chords = [(c["beat"], M.chord_label((c["root"] + shift) % 12, c["quality"], flats)) for c in result["chords"]] if level != "full" or result["kind"] == "song" else []
    if kind == "xml":
        return N.musicxml(result["title"], notes, chords, result["origin"], result["beatsPerBar"], result["bpm"], fifths, flats, letters,
                          meter=result.get("meter"))
    raise ValueError(kind)
