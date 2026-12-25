"""Rhythm the way printed piano music writes it.

Three steps, all tested against public-domain scores played on a piano (see bench/):
1. find_meter: which pulse is the beat, how fast it is, and how it divides (in 2s like 4/4, or in 3s like
   6/8 and 12/8). It also catches the beat tracker's usual mistakes: counting at double or half speed, and
   locking onto every third sixteenth (it heard Shape of You at 128 instead of 96).
2. quantise: snap each note onto a rhythm that real sheet music actually uses. Which rhythms are common
   was counted from ~1,000 published scores (server/rhythm_prior.json, made by bench/learn_prior.py).
3. note lengths: a note lasts until the next one unless there's a real gap, so the page isn't full of
   tiny rests.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

G = 12  # spots per beat: 16ths are 3 apart, triplet 8ths 4 apart, 8ths in 6/8 are 4 apart

_PRIOR = None


def _prior():
    global _PRIOR
    if _PRIOR is None:
        raw = json.loads((Path(__file__).with_name("rhythm_prior.json")).read_text())
        out = {}
        for kind in ("simple", "compound"):
            pats = {tuple(int(x) for x in k.split(",")) if k else (): v for k, v in raw["patterns"][kind].items()}
            pats = {p: c for p, c in pats.items() if _clean(p, kind)}
            # every plain subdivision is allowed, rarely-seen ones just cost more
            for p in _basics(kind):
                pats.setdefault(p, 0)
            total = sum(pats.values()) + 0.5 * len(pats)
            by_n = {}
            for p, c in pats.items():
                lp = math.log((c + 0.5) / total)
                by_n.setdefault(len(p), []).append((p, lp))
            out[kind] = by_n
        _PRIOR = out
    return _PRIOR


def _clean(p, kind):
    """One kind of subdivision per beat, as printed music does (no 16ths mixed with triplets)."""
    if not p:
        return True
    if kind == "simple":
        return all(s % 3 == 0 for s in p) or all(s % 4 == 0 for s in p) or all(s % 2 == 0 for s in p) and any(s % 4 for s in p) and not any(s % 3 == 0 and s % 6 for s in p)
    return all(s % 2 == 0 for s in p) or all(s % 3 == 0 for s in p)


def _basics(kind):
    import itertools
    grids = [(0, 3, 6, 9), (0, 4, 8)] if kind == "simple" else [(0, 4, 8), (0, 2, 4, 6, 8, 10)]
    out = set()
    for g in grids:
        for r in range(0, len(g) + 1):
            for c in itertools.combinations(g, r):
                out.add(c)
    return out


# ---------------------------------------------------------------- 1. meter

class Meter:
    def __init__(self, num, den, bpb, beat_ql, kind):
        self.num, self.den, self.bpb, self.beat_ql, self.kind = num, den, bpb, beat_ql, kind
        self.loose = False

    def as_dict(self):
        return {"num": self.num, "den": self.den, "bpb": self.bpb, "beatQl": self.beat_ql, "kind": self.kind}

    def __repr__(self):
        return f"{self.num}/{self.den}"


def _extend(beats, duration):
    beats = np.asarray(beats, dtype=float)
    period = float(np.median(np.diff(beats)))
    head, t = [], beats[0] - period
    while t > -period:
        head.append(t)
        t -= period
    tail, t = [], beats[-1] + period
    while t < duration + 2 * period:
        tail.append(t)
        t += period
    return np.concatenate([np.array(head[::-1]), beats, np.array(tail)])


def _regrid(beats, ratio, offset):
    """New beat times: one new beat every 1/ratio old beats, starting offset old beats in."""
    idx = np.arange(len(beats), dtype=float)
    step = 1.0 / ratio
    new_idx = np.arange(offset, len(beats) - 1 + 1e-9, step)
    return np.interp(new_idx, idx, beats)


def _fit(times, weights, beats, kind):
    """How well the note starts sit on the spots this kind of beat allows (0..1)."""
    idx = np.arange(len(beats), dtype=float)
    x = np.interp(times, beats, idx)
    period = np.interp(times, beats[:-1], np.diff(beats))
    frac = x - np.floor(x)
    if kind == "simple":
        spots = [(0, 1.0), (0.5, 0.92), (0.25, 0.75), (0.75, 0.75), (1.0, 1.0)]
    else:
        spots = [(0, 1.0), (1 / 3, 0.92), (2 / 3, 0.92), (1 / 6, 0.6), (0.5, 0.6), (5 / 6, 0.6), (1.0, 1.0)]
    def score(fr, per):
        best = np.zeros_like(fr)
        for s, w in spots:
            err = (fr - s) * per
            best = np.maximum(best, w * np.exp(-0.5 * (err / 0.028) ** 2))
        return best
    got = float(np.sum(score(frac, period) * weights) / (np.sum(weights) + 1e-9))
    # what notes at random times would score on this grid: a finer grid fits anything better
    u = np.linspace(0, 1, 241)
    chance = float(np.mean(score(u, np.full_like(u, float(np.median(np.diff(beats)))))))
    return max(1e-3, (got - chance) / (1 - chance))


def _on_beat(times, weights, beats):
    """Share of the bass that lands on a beat. In the right grid the bass sits on beats; read 6/8 as 3/4
    (or Shape of You at 128) and half the bass falls between them."""
    idx = np.arange(len(beats), dtype=float)
    x = np.interp(times, beats, idx)
    period = np.interp(times, beats[:-1], np.diff(beats))
    err = (x - np.round(x)) * period
    on = np.exp(-0.5 * (err / 0.035) ** 2)
    return float(np.sum(on * weights) / (np.sum(weights) + 1e-9))


def _bar_pattern_score(times, weights, beats, bpb, phase):
    """Bars of the right length repeat: compare each bar's rhythm with the next bars'."""
    idx = np.arange(len(beats), dtype=float)
    x = np.interp(times, beats, idx) - phase
    n_bars = int(np.ceil((len(beats)) / bpb)) + 1
    slots = bpb * 4
    m = np.zeros((n_bars + 1, slots))
    bar = np.floor(x / bpb).astype(int)
    pos = np.round((x / bpb - np.floor(x / bpb)) * slots).astype(int) % slots
    ok = (bar >= 0) & (bar < n_bars)
    np.add.at(m, (bar[ok], pos[ok]), weights[ok])
    norms = np.linalg.norm(m, axis=1) + 1e-9
    sims = []
    for lag in (1, 2):
        a, b = m[:-lag], m[lag:]
        good = (norms[:-lag] > 1e-6) & (norms[lag:] > 1e-6)
        if good.sum():
            sims.append(float(np.mean(np.sum(a[good] * b[good], axis=1) / (norms[:-lag][good] * norms[lag:][good]))))
    return max(sims) if sims else 0.0


def bass_weights(notes, tol=0.05):
    """Weight of each note as a downbeat clue: the lowest note of a chord, if it's in the bass, counts most."""
    order = sorted(range(len(notes)), key=lambda i: notes[i]["start"])
    w = np.zeros(len(notes))
    i = 0
    while i < len(order):
        j = i
        while j < len(order) and notes[order[j]]["start"] - notes[order[i]]["start"] <= tol:
            j += 1
        grp = order[i:j]
        lo = min(grp, key=lambda k: notes[k]["pitch"])
        p = notes[lo]["pitch"]
        w[lo] = 1.0 + max(0, 57 - p) / 12 if p <= 57 else 0.2
        i = j
    return w


def align_beats(beats, times, weights):
    """The beat tracker hears a beat ~50-70 ms after the note actually starts (its onset curve lags).
    Slide the beats so the notes that fall near a beat sit right on it."""
    if len(times) < 8 or len(beats) < 4:
        return beats
    period = float(np.median(np.diff(beats)))
    j = np.clip(np.searchsorted(beats, times), 1, len(beats) - 1)
    near = np.where(np.abs(times - beats[j - 1]) < np.abs(times - beats[j]), beats[j - 1], beats[j])
    d = times - near
    ok = np.abs(d) < 0.15 * period
    if ok.sum() < 6:
        return beats
    order = np.argsort(d[ok])
    cw = np.cumsum(weights[ok][order])
    shift = float(d[ok][order][np.searchsorted(cw, cw[-1] / 2)])
    return beats + shift


def find_meter(beats, duration, times, weights, low_weights=None, allow_compound=True, four_bias=0.05, log=lambda *a: None):
    """beats: tracked beat times. times/weights: note starts (louder/lower = heavier).
    Returns (beats, Meter, phase) where phase is the beat index of the first downbeat."""
    times = np.asarray(times, dtype=float)
    weights = np.asarray(weights, dtype=float)
    beats = align_beats(np.asarray(beats, dtype=float), times, weights)
    best = None
    allc = []
    tries = [(1.0, 0.0), (2.0, -0.3), (0.5, -0.25), (0.75, -0.25), (4 / 3, -0.25), (1.5, -0.4), (2 / 3, -0.4)]
    for ratio, bonus in tries:
        step = 1.0 / ratio
        offsets = sorted({o for o in (0.0, 1 / 3, 0.5, 2 / 3, 1.0, 4 / 3, 1.5, 5 / 3) if o < step - 1e-6}) or [0.0]
        for off in offsets:
            nb = _regrid(beats, ratio, off)
            if len(nb) < 8:
                continue
            period = float(np.median(np.diff(nb)))
            bpm = 60.0 / period
            for kind in (("simple", "compound") if allow_compound else ("simple",)):
                if kind == "simple" and not 50 <= bpm <= 190:
                    continue
                if kind == "compound" and not 40 <= bpm <= 135:
                    continue
                fit = _fit(times, weights, nb, kind)
                center = 100.0 if kind == "simple" else 72.0
                tempo_lp = -0.5 * (math.log(bpm / center) / 0.45) ** 2
                kind_lp = 0.0 if kind == "simple" else -0.12
                lw = low_weights if low_weights is not None else weights
                bass = _on_beat(times, lw, nb)
                score = 6.0 * math.log(fit + 1e-6) + tempo_lp + bonus + kind_lp + 3.0 * math.log(min(bass, 0.7) + 0.05)
                # bar length and where beat 1 is: chosen inside this beat grid only
                inner = None
                for bpb in ((3, 4) if kind == "simple" else (2, 4)):
                    for ph in range(bpb):
                        rep = _bar_pattern_score(times, weights, nb, bpb, ph)
                        acc = _downbeat(times, lw, nb, bpb, ph)
                        sc = 2.0 * rep + 1.0 * acc + (four_bias if bpb == 4 else 0.0)
                        if inner is None or sc > inner[0]:
                            inner = (sc, bpb, ph, rep, acc)
                sc, bpb, ph, rep, acc = inner
                s = score + 2.0 * rep + (four_bias if bpb == 4 else 0.0)
                allc.append((round(s, 2), kind, bpb, ph, round(bpm, 1), round(fit, 3), round(rep, 3), round(acc, 2), round(bass, 2), round(ratio, 2), round(off, 2)))
                if best is None or s > best[0]:
                    best = (s, nb, kind, bpb, ph, bpm, fit, rep, ratio)
    s, nb, kind, bpb, ph, bpm, fit, rep, ratio = best
    import os
    if os.environ.get("NB_METER_DEBUG"):
        seen = set()
        for c in sorted(allc, reverse=True):
            k = (c[1], c[2], c[9])
            if k in seen:
                continue
            seen.add(k)
            log("  cand", c)
            if len(seen) > 9:
                break
    log(f"meter: {kind} bpb={bpb} beat_bpm={bpm:.1f} ratio={ratio:.2f} fit={fit:.3f} rep={rep:.3f}")
    # a very free performance (lots of rubato) can't be pinned to exact rhythms: write it plainly
    loose = fit < 0.3 or rep < 0.35
    nb = _extend(nb, duration)
    if kind == "compound":
        # slow swaying songs (Perfect) are printed in 12/8, quicker ones (jigs) in 6/8
        bpb = 4 if bpm < 80 else 2
        meter = Meter(3 * bpb, 8, bpb, 1.5, "compound")
    elif bpb == 3 and bpm >= 128:
        # a fast three is counted in eighths: Für Elise is printed in 3/8
        meter = Meter(3, 8, 3, 0.5, "simple")
    else:
        meter = Meter(bpb, 4, bpb, 1.0, "simple")
    meter.loose = bool(loose)
    return nb, meter, bpm


def downbeat_phase(times, weights, beats, bpb):
    best = (0, -1e9)
    for ph in range(bpb):
        a = _downbeat(times, weights, beats, bpb, ph) + 0.6 * _bar_pattern_score(times, weights, beats, bpb, ph)
        if a > best[1]:
            best = (ph, a)
    return best[0]


def _downbeat(times, weights, beats, bpb, ph):
    """How much heavier (lower, louder) the notes on beat 1 are than on the other beats, -1..1."""
    idx = np.arange(len(beats), dtype=float)
    x = np.interp(times, beats, idx)
    near = np.abs(x - np.round(x)) < 0.12
    b = np.round(x).astype(int)
    if not near.any():
        return 0.0
    lo, hi = b[near].min(), b[near].max()
    mass = np.zeros(hi - lo + 1)
    np.add.at(mass, b[near] - lo, weights[near])
    pos = (np.arange(lo, hi + 1) - ph) % bpb
    down = mass[pos == 0].mean() if (pos == 0).any() else 0.0
    allm = mass.mean() + 1e-9
    return float(np.clip(np.log((down + 0.05 * allm) / (allm * 1.05)), -1, 1))


# ---------------------------------------------------------------- 2. quantise

def _clusters(starts, tol):
    order = np.argsort(starts)
    groups, cur = [], [order[0]] if len(order) else []
    for i in order[1:]:
        if starts[i] - starts[cur[0]] <= tol:
            cur.append(i)
        else:
            groups.append(cur)
            cur = [i]
    if cur:
        groups.append(cur)
    return groups


def quantise_onsets(x, period_s, kind, max_level=None, sigma=0.030, trip_lp=0.0):
    """x: onset positions in beats (sorted, already merged into chords). Returns snapped positions.
    Each beat gets the most likely printed rhythm given how far each onset would move."""
    prior = _prior()[kind]
    x = np.asarray(x, dtype=float)
    out = np.empty_like(x)
    if not len(x):
        return out
    # a note just before a beat belongs to that beat
    owner = np.floor(x + 1.0 / 24).astype(int)
    i = 0
    while i < len(x):
        b = owner[i]
        j = i
        while j < len(x) and owner[j] == b:
            j += 1
        pos = x[i:j] - b
        k = j - i
        cands = prior.get(k, [])
        if max_level is not None:
            cands = [(p, lp) for p, lp in cands if all(s % max_level == 0 for s in p)]
        best = None
        for p, lp in cands:
            if kind == "simple" and any(sl % 3 for sl in p):
                lp += trip_lp
            slots = np.array(p, dtype=float) / G
            err = (pos - slots) * period_s
            cost = lp - 0.5 * float(np.sum((err / sigma) ** 2))
            if best is None or cost > best[0]:
                best = (cost, slots)
        if best is None:
            step = (max_level or 3) / G
            slots = np.round(pos / step) * step
            slots = np.minimum(slots, 1 - step)
            for t in range(1, len(slots)):  # keep them in order and apart
                slots[t] = max(slots[t], slots[t - 1] + step)
            slots = np.minimum(slots, 1 - step)
        else:
            slots = best[1]
        out[i:j] = b + slots
        i = j
    # merging two onsets onto one spot can happen at the fallback; keep order
    return out


def quantise_notes(notes, bmap, meter, period_s, hand_key="hand", max_level=None, mono=False, legato_gap=0.5, sung=False):
    """notes: dicts with start/end seconds. Adds beat/dur (in beats) snapped to printed rhythms and
    start/end times that match the sheet exactly."""
    if not notes:
        return []
    starts = np.array([n["start"] for n in notes])
    x_all = bmap.to_beat(starts)
    tol_beats = min(0.09, 0.045 / max(period_s, 1e-3))
    groups = _clusters(x_all, tol_beats)
    centers = np.array([float(np.median(x_all[g])) for g in groups])
    order = np.argsort(centers)
    # singers drift more than pianists, and pop sheets almost never write a sung line in triplets
    if (sung or meter.loose) and meter.kind == "simple" and max_level is None:
        max_level = 3  # a sung line (or a very free performance) stays on the 16th grid, like pop sheets
    q = quantise_onsets(centers[order], period_s, meter.kind, max_level,
                        sigma=0.045 if sung else 0.030, trip_lp=0.0 if sung else math.log(0.12))
    snapped = np.empty(len(notes))
    for rank, gi in enumerate(order):
        for i in groups[gi]:
            snapped[i] = q[rank]
    out = []
    for i, n in enumerate(notes):
        out.append({**n, "beat": round(float(snapped[i]) * G) / G})
    if mono:  # one note at a time: when two land on the same spot keep the one that was held longer
        keep = {}
        for n in out:
            k = (n["beat"], n.get(hand_key))
            if k not in keep or (n["end"] - n["start"]) > (keep[k]["end"] - keep[k]["start"]):
                keep[k] = n
        out = list(keep.values())
    out = _dedupe(out, hand_key)
    _lengths(out, bmap, meter, hand_key, mono, legato_gap)
    for n in out:
        n["start"] = float(bmap.to_time(n["beat"]))
        n["end"] = float(bmap.to_time(n["beat"] + n["dur"]))
    return out


def _dedupe(notes, hand_key):
    seen, out = set(), []
    for n in sorted(notes, key=lambda n: (n["beat"], -n["pitch"])):
        k = (n["pitch"], n["beat"], n.get(hand_key))
        if k in seen:
            continue
        seen.add(k)
        out.append(n)
    return out


def _lengths(notes, bmap, meter, hand_key, mono, legato_gap):
    """Printed music holds a note until the next one in that hand unless there's a real break;
    a break becomes a rest only when it's at least half a beat (a third in 6/8)."""
    unit = 1.0 / 3 if meter.kind == "compound" else 0.5
    by_hand = {}
    for n in notes:
        by_hand.setdefault(n.get(hand_key, "R"), []).append(n)
    for hn in by_hand.values():
        onsets = sorted({n["beat"] for n in hn})
        nxt = {b: (onsets[i + 1] if i + 1 < len(onsets) else None) for i, b in enumerate(onsets)}
        for n in hn:
            b0 = n["beat"]
            rel = float(bmap.to_beat(n["end"]))
            nb = nxt[b0]
            # snap the release to the nearest half beat (third in 6/8), at least one spot long
            r = round(rel / unit) * unit
            if r <= b0 + 1e-9:
                r = b0 + unit if nb is None else min(nb, b0 + unit)
            if nb is not None:
                gap = nb - rel
                if gap < legato_gap or r >= nb:
                    r = nb
                elif mono:
                    r = min(r, nb)
            else:
                r = max(r, b0 + unit)
            if mono and nb is not None:
                r = min(r, nb)
            n["dur"] = max(1.0 / G, round((r - b0) * G) / G)
