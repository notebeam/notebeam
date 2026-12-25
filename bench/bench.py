"""Run reference scores through Notebeam (piano mode) and score the written rhythm against the original.
usage: bench.py [names...]   (transcriptions are cached in bench/cache, so only the rhythm steps rerun)"""
import os, sys, json, hashlib, pickle, warnings, io, contextlib
warnings.filterwarnings("ignore")
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from music21 import corpus, converter, stream, chord, meter
from server import pipeline as P
from render import render
from cases import CASES

CACHE = HERE / "cache"; CACHE.mkdir(exist_ok=True)
_orig = P.transcribe_piano
def cached_transcribe(wav):
    h = hashlib.md5(Path(wav).read_bytes()).hexdigest()[:16]
    f = CACHE / f"tk_{h}.pkl"
    if f.exists(): return pickle.loads(f.read_bytes())
    r = _orig(wav); f.write_bytes(pickle.dumps(r)); return r
P.transcribe_piano = cached_transcribe

def load(c):
    s = corpus.parse(c["path"], number=c["number"]) if c.get("number") else corpus.parse(c["path"])
    if isinstance(s, stream.Opus): s = s.scores[0]
    return s

def ref_notes(s, max_ql, bass):
    out = []
    for n in s.stripTies().flatten().notes:
        off = float(n.offset)
        if off >= max_ql: break
        for p in (n.pitches if isinstance(n, chord.Chord) else [n.pitch]):
            if n.quarterLength > 0: out.append((p.midi, off, float(n.quarterLength)))
    ts = s.recurse().getElementsByClass(meter.TimeSignature)[0]
    if bass:  # a simple left hand: the beat's melody note two octaves down, held for the beat
        beat_ql = ts.beatDuration.quarterLength
        mel = sorted(out, key=lambda x: x[1])
        b = 0.0
        pick = float(s.flatten().notes[0].offset)  # pickup aware
        b = pick
        while b < min(max_ql, mel[-1][1] + 0.01):
            here = [m for m in mel if m[1] <= b + 1e-6]
            if here:
                p = here[-1][0]
                while p > 52: p -= 12
                out.append((p, b, beat_ql))
            b += beat_ql
    return sorted(out, key=lambda x: (x[1], x[0])), ts.ratioString

def score_out(xml):
    s = converter.parseData(xml, format="musicxml")
    ts = s.recurse().getElementsByClass(meter.TimeSignature)[0].ratioString
    mm = s.recurse().getElementsByClass("MetronomeMark")
    q_bpm = mm[0].getQuarterBPM() if mm else None
    notes = []
    for n in s.stripTies().flatten().notes:
        for p in (n.pitches if isinstance(n, chord.Chord) else [n.pitch]):
            notes.append((p.midi, float(n.offset), float(n.quarterLength)))
    raw = s.flatten()
    ties = sum(1 for n in raw.notes if n.tie is not None and n.tie.type in ("start",))
    rests = len(raw.getElementsByClass("Rest"))
    n_notes = len(raw.notes)
    tuplets = sum(1 for n in raw.notesAndRests if n.duration.tuplets)
    tiny = sum(1 for n in raw.notesAndRests if n.quarterLength < 0.25 - 1e-6 and not n.duration.tuplets)
    measures = len(s.parts[0].getElementsByClass("Measure"))
    return dict(ts=ts, q_bpm=q_bpm, notes=sorted(notes, key=lambda x: (x[1], x[0])), ties=ties, rests=rests,
                n_events=n_notes, tuplets=tuplets, tiny=tiny, measures=measures)

def match(ref, out, max_ql):
    """Best global shift; onset F1 (same pitch, same written position) and duration agreement."""
    out = [o for o in out]
    best = (0, 0, 0)
    cands = set()
    for r in ref[:12]:
        for o in out[:40]:
            if o[0] == r[0]: cands.add(round(o[1] - r[1], 4))
    for sh in cands:
        os_ = {}
        for p, on, d in out: os_.setdefault((p, round(on - sh, 3)), d)
        hit = dur = 0
        for p, on, d in ref:
            k = (p, round(on, 3))
            if k in os_:
                hit += 1
                if abs(os_[k] - d) < 0.02: dur += 1
        if hit > best[0]: best = (hit, dur, sh)
    hit, dur, sh = best
    lo = min(r[1] for r in ref); hi = max(r[1] for r in ref)
    n_out = len({(p, round(on, 3)) for p, on, d in out if lo - 1e-6 <= on - sh <= hi + 1e-6})
    prec = hit / max(1, n_out); rec = hit / max(1, len(ref))
    f1 = 2 * prec * rec / max(1e-9, prec + rec)
    return dict(onset_f1=round(f1, 3), dur_ok=round(dur / max(1, hit), 3), shift=sh)

def run(c):
    s = load(c)
    max_ql = c["secs"] * c["qbpm"] / 60
    ref, ts = ref_notes(s, max_ql, c.get("bass"))
    sec = 60 / c["qbpm"]
    wav = HERE / "audio" / f"{c['name']}.wav"; wav.parent.mkdir(exist_ok=True)
    if not wav.exists():
        render([(p, on * sec, (on + d) * sec, 0.7) for p, on, d in ref], seed=1, out=wav)
    work = HERE / "work" / c["name"]
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        res = P.process(wav, work, kind="piano", title=c["name"])
    if os.environ.get("NB_METER_DEBUG"):
        print(c["name"], "".join(l + "\n" for l in buf.getvalue().splitlines() if "meter" in l or "cand" in l))
    xml = P.render_files(res, "full", 0, False, "xml")
    (HERE / "out").mkdir(exist_ok=True); (HERE / "out" / f"{c['name']}.musicxml").write_text(xml)
    o = score_out(xml)
    m = match(ref, o["notes"], max_ql)
    ref_rests = sum(1 for _ in s.flatten().getElementsByClass("Rest"))
    return dict(name=c["name"], ts_ref=ts, ts_out=o["ts"], tempo_ratio=round((o["q_bpm"] or 0) / c["qbpm"], 3),
                **m, ties=o["ties"], rests=o["rests"], tiny=o["tiny"], tuplets=o["tuplets"], events=o["n_events"], ref_notes=len(ref))

if __name__ == "__main__":
    names = sys.argv[1:]
    rows = []
    for c in CASES:
        if names and c["name"] not in names: continue
        try: r = run(c)
        except Exception as e:
            import traceback; traceback.print_exc(); r = dict(name=c["name"], error=repr(e))
        rows.append(r); print(json.dumps(r), flush=True)
    ok = [r for r in rows if "error" not in r]
    if ok:
        fam = lambda t: {"12/8": "6/8", "2/4": "4/4", "2/2": "4/4"}.get(t, t)
        print("SUMMARY meter_family_ok=%d/%d meter_ok=%d/%d" % (sum(fam(r["ts_ref"]) == fam(r["ts_out"]) for r in ok), len(ok), sum(r["ts_ref"] == r["ts_out"] for r in ok), len(ok)))
        print("SUMMARY meter_ok=%d/%d tempo_ok=%d/%d mean_onset_f1=%.3f mean_dur_ok=%.3f" % (
            sum(r["ts_ref"] == r["ts_out"] for r in ok), len(ok),
            sum(abs(r["tempo_ratio"] - 1) < 0.1 for r in ok), len(ok),
            np.mean([r["onset_f1"] for r in ok]), np.mean([r["dur_ok"] for r in ok])))
