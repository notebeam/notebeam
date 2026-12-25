"""Write MusicXML (grand staff, chord symbols, optional letter names) and MIDI."""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

import pretty_midi

STEPS_SHARP = [("C", 0), ("C", 1), ("D", 0), ("D", 1), ("E", 0), ("F", 0), ("F", 1), ("G", 0), ("G", 1), ("A", 0), ("A", 1), ("B", 0)]
STEPS_FLAT = [("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0), ("G", -1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0)]


def spell(midi: int, flats: bool):
    step, alter = (STEPS_FLAT if flats else STEPS_SHARP)[midi % 12]
    octave = midi // 12 - 1
    return step, alter, octave


def letter(midi: int, flats: bool) -> str:
    step, alter, _ = spell(midi, flats)
    return step + ("#" if alter == 1 else "b" if alter == -1 else "")


U = 12            # spots per beat (matches server/rhythm.py)
DIV = 24          # MusicXML divisions per quarter: fits 32nds, 16ths, triplets and 6/8 at once
QL_TYPES = {6.0: ("whole", 1), 4.0: ("whole", 0), 3.0: ("half", 1), 2.0: ("half", 0), 1.5: ("quarter", 1), 1.0: ("quarter", 0),
            0.75: ("eighth", 1), 0.5: ("eighth", 0), 0.375: ("16th", 1), 0.25: ("16th", 0), 0.1875: ("32nd", 1), 0.125: ("32nd", 0)}
BEAMS = {"eighth": 1, "16th": 2, "32nd": 3}


def _meter_of(meter, bpb):
    if isinstance(meter, dict) and meter.get("num"):
        return meter["num"], meter["den"], int(meter["bpb"]), float(meter["beatQl"]), meter.get("kind", "simple")
    return int(bpb), 4, int(bpb), 1.0, "simple"


class _Bar:
    """Writes one staff of one bar the way engravers do: beats stay visible, rests sit on beats,
    syncopations use the familiar 8th-quarter-8th shapes, and short notes are beamed by the beat."""

    def __init__(self, bar_u, beat_ql, kind, bpb, start_u=0):
        self.bar_u, self.beat_ql, self.kind, self.bpb, self.start_u = bar_u, beat_ql, kind, bpb, start_u

    def ql(self, u):
        return u * self.beat_ql / U

    def regular(self, u):
        return round(self.ql(u), 6) in QL_TYPES

    def pieces(self, pos, end, rest, trip):
        out = []
        while pos < end:
            L = self._choose(pos, end, rest, trip)
            out.append((pos, L))
            pos += L
        return out

    def _choose(self, pos, end, rest, trip):
        b = pos // U
        if trip.get(b):
            nb = (b + 1) * U
            if pos % U == 0 and end >= nb:
                return U
            for L in (8, 4, 2):
                if pos + L <= min(end, nb) and (pos % U) % 2 == 0:
                    return L
            return min(end, nb) - pos
        lens = sorted({L for L in range(1, end - pos + 1) if self.regular(L)}, reverse=True)
        on_beat = pos % U == 0
        for L in lens:
            e = pos + L
            # never run into a triplet beat
            if any(trip.get(k) for k in range(b + 1, (e - 1) // U + 1)):
                continue
            if rest:
                if on_beat:
                    if L < U:
                        pass
                    elif L % U:
                        continue
                    elif L == U:
                        pass
                    elif self.kind == "compound":
                        if not (L == 2 * U and b % 2 == 0):
                            continue
                    elif not (L == 2 * U and self.bpb == 4 and b % 2 == 0):
                        continue
                else:
                    if e > (b + 1) * U or QL_TYPES[round(self.ql(L), 6)][1]:
                        continue
            else:
                if on_beat:
                    # a long note on a beat is fine, but in 4/4 one that starts on beat 2 or 4 and runs past
                    # the next beat by a fraction is clearer tied
                    if e % U and e > (b + 1) * U and not (self.kind == "simple" and e - pos == U + U // 2):
                        continue
                else:
                    if e <= (b + 1) * U:
                        pass
                    elif self.kind == "simple" and pos % U == U // 2 and L in (U, U + U // 2) and e % U == 0 or \
                            self.kind == "simple" and pos % U == U // 2 and L == U:
                        pass  # the syncopated quarter / dotted quarter on the "and"
                    else:
                        continue
            return L
        # nothing regular fits: take the biggest regular piece up to the next beat
        nb = min(end, (b + 1) * U)
        for L in range(nb - pos, 0, -1):
            if self.regular(L):
                return L
        return nb - pos


def _sanitize(events, total_u, kind):
    """One subdivision per beat: if a beat holds triplet spots, every edge in it moves to a triplet spot,
    otherwise to a 16th spot. Returns events and {beat: True} for triplet beats."""
    edges = {}
    for s, d, ps in events:
        for t in (s, s + d):
            edges.setdefault(t // U, set()).add(t % U)
    trip = {}
    for b, es in edges.items():
        if kind == "simple" and any(e % 4 == 0 and e % 3 for e in es) or kind == "simple" and any(e % 2 == 0 and e % 3 and e % 4 for e in es):
            trip[b] = True

    def snap(t):
        b, r = divmod(t, U)
        if kind == "compound":
            r = int(round(r / 2.0) * 2)
        elif trip.get(b):
            r = int(round(r / 4.0) * 4)
        else:
            r = int(round(r / 3.0) * 3)
        return b * U + r

    out = []
    for s, d, ps in events:
        a, e = snap(s), snap(s + d)
        if e <= a:
            e = a + (2 if kind == "compound" else 4 if trip.get(a // U) else 3)
        out.append([a, e - a, ps])
    out.sort(key=lambda x: x[0])
    clean = []
    for ev in out:
        if clean and ev[0] == clean[-1][0]:
            clean[-1][2] = sorted(set(clean[-1][2]) | set(ev[2]))
            clean[-1][1] = max(clean[-1][1], ev[1])
            continue
        if clean and clean[-1][0] + clean[-1][1] > ev[0]:
            clean[-1][1] = ev[0] - clean[-1][0]
        clean.append(ev)
    return [tuple(e) for e in clean if e[1] > 0], trip


def _events(notes, origin: float, hand: str):
    """A hand's notes as (start, length, [pitches]) on the 12-per-beat grid, one chord at a time."""
    by_start = {}
    for n in notes:
        if n.get("hand", "R") != hand:
            continue
        s = int(round((n["beat"] - origin) * U))
        d = max(1, int(round(n["dur"] * U)))
        by_start.setdefault(s, []).append((n["pitch"], d))
    starts = sorted(by_start)
    ev = []
    for i, s in enumerate(starts):
        ps = sorted({p for p, _ in by_start[s]})
        d = max(d for _, d in by_start[s])
        if i + 1 < len(starts):
            d = min(d, starts[i + 1] - s)
        ev.append((s, max(1, d), ps))
    return ev


def _note_xml(pitch, dur, chord, staff, voice, flats, tie_start, tie_stop, lyric, typ, dots, tup=None, beams=None):
    x = ["<note>"]
    if chord:
        x.append("<chord/>")
    if pitch is None:
        x.append("<rest/>")
    else:
        step, alter, octave = spell(pitch, flats)
        x.append(f"<pitch><step>{step}</step>{f'<alter>{alter}</alter>' if alter else ''}<octave>{octave}</octave></pitch>")
    x.append(f"<duration>{dur}</duration>")
    if tie_stop:
        x.append('<tie type="stop"/>')
    if tie_start:
        x.append('<tie type="start"/>')
    x.append(f"<voice>{voice}</voice><type>{typ}</type>" + "<dot/>" * dots)
    if tup:
        x.append("<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>")
    if staff:
        x.append(f"<staff>{staff}</staff>")
    if beams and not chord:
        for lvl, kind in beams:
            x.append(f'<beam number="{lvl}">{kind}</beam>')
    nots = []
    if tie_stop:
        nots.append('<tied type="stop"/>')
    if tie_start:
        nots.append('<tied type="start"/>')
    if tup in ("start", "stop", "both") and not chord:
        if tup in ("start", "both"):
            nots.append('<tuplet type="start" bracket="no" show-number="actual"/>')
        if tup in ("stop", "both"):
            nots.append('<tuplet type="stop"/>')
    if nots:
        x.append(f"<notations>{''.join(nots)}</notations>")
    if lyric:
        x.append(f'<lyric number="1"><syllabic>single</syllabic><text>{escape(lyric)}</text></lyric>')
    x.append("</note>")
    return "".join(x)


def _beam_groups(items, bar, num, den):
    """items: dicts with pos/len/typ/rest. Sets item['beams'] = [(level, begin|continue|end|forward hook|backward hook)]."""
    if bar.kind == "compound":
        group_u = U
    elif den == 8:
        group_u = bar.bar_u  # 3/8: the whole bar is one beamed group
    else:
        group_u = U
    groups = {}
    for it in items:
        groups.setdefault(it["pos"] // group_u, []).append(it)
    # 4/4: two beats of plain 8ths join into one group of four
    if bar.kind == "simple" and den == 4 and bar.bpb == 4:
        for a in (0, 2):
            g1, g2 = groups.get(a, []), groups.get(a + 1, [])
            plain = lambda g: len(g) == 2 and all(not i["rest"] and i["typ"] == "eighth" and not i["dots"] and not i.get("tup") for i in g)
            if plain(g1) and plain(g2):
                groups[a] = g1 + g2
                groups.pop(a + 1, None)
    for g in groups.values():
        run = []
        for it in g + [None]:
            if it is not None and not it["rest"] and it["typ"] in BEAMS:
                run.append(it)
                continue
            if len(run) >= 2:
                _set_beams(run)
            run = []


def _set_beams(run):
    lv = [BEAMS[i["typ"]] for i in run]
    for k, it in enumerate(run):
        bs = []
        for level in range(1, lv[k] + 1):
            prev = k > 0 and lv[k - 1] >= level
            nxt = k + 1 < len(run) and lv[k + 1] >= level
            if level == 1:
                bs.append((1, "begin" if k == 0 else "end" if k == len(run) - 1 else "continue"))
            elif prev and nxt:
                bs.append((level, "continue"))
            elif prev:
                bs.append((level, "end"))
            elif nxt:
                bs.append((level, "begin"))
            else:
                bs.append((level, "forward hook" if k == 0 or (k + 1 < len(run) and lv[k - 1] < level and lv[k + 1] < level and k == 0) else "backward hook"))
        it["beams"] = bs


def _staff_measures(events, bounds, bar, staff, voice, flats, letters, num, den, harmonies=None):
    """bounds: list of (start_u, end_u) per measure. Returns a list of xml chunks per measure."""
    harmonies = dict(harmonies or {})
    total = bounds[-1][1]
    events, trip = _sanitize(events, total, bar.kind)
    # timeline with rests
    tl, cur = [], bounds[0][0]
    for s, d, ps in events:
        if s < cur:
            continue
        if s > cur:
            tl.append((cur, s - cur, None))
        e = min(s + d, total)
        tl.append((s, e - s, ps))
        cur = e
    if cur < total:
        tl.append((cur, total - cur, None))
    per = [[] for _ in bounds]
    mi = 0
    for s, d, ps in tl:
        pos, end = s, s + d
        first = True
        while pos < end:
            while mi < len(bounds) and pos >= bounds[mi][1]:
                mi += 1
            if mi >= len(bounds):
                break
            m0, m1 = bounds[mi]
            seg_end = min(end, m1)
            # bar-relative positions (a pickup bar is counted from where a full bar would start)
            base = m1 - bar.bar_u
            for p, L in bar.pieces(pos - base, seg_end - base, ps is None, {k - base // U: v for k, v in trip.items()} if base % U == 0 else {}):
                per[mi].append({"pos": p, "len": L, "abs": base + p, "ps": ps, "rest": ps is None, "first": first,
                                "last": base + p + L >= end})
                first = False
            pos = seg_end
    out = []
    for mi, items in enumerate(per):
        m0, m1 = bounds[mi]
        # whole-bar rest
        if items and all(i["rest"] for i in items) and m1 - m0 == bar.bar_u:
            out.append([f'<note><rest measure="yes"/><duration>{int(bar.bar_u * bar.beat_ql / U * DIV)}</duration><voice>{voice}</voice><staff>{staff}</staff></note>'])
            continue
        base = m1 - bar.bar_u
        local_trip = {k - base // U: v for k, v in trip.items()}
        for it in items:
            q = bar.ql(it["len"])
            b = it["pos"] // U
            if local_trip.get(b) and it["len"] < U:
                typ, dots = QL_TYPES.get(round(q * 1.5, 6), ("eighth", 0))
                it["tup"] = True
            else:
                typ, dots = QL_TYPES.get(round(q, 6), ("16th", 0))
            it["typ"], it["dots"] = typ, dots
        # tuplet brackets: one per triplet beat
        tb = {}
        for it in items:
            if it.get("tup"):
                tb.setdefault(it["pos"] // U, []).append(it)
        for g in tb.values():
            if len(g) == 1:
                g[0]["tup"] = "both"
            else:
                g[0]["tup"], g[-1]["tup"] = "start", "stop"
                for it in g[1:-1]:
                    it["tup"] = "mid"
        _beam_groups(items, bar, num, den)
        xs = []
        for it in items:
            dur = int(round(bar.ql(it["len"]) * DIV))
            a = it["abs"]
            hs = [h for h in list(harmonies) if a <= h < a + it["len"]]
            for h in sorted(hs):
                hx = harmonies.pop(h)
                off = int(round(bar.ql(h - a) * DIV))
                xs.append(hx.replace("</harmony>", f"<offset>{off}</offset></harmony>") if off else hx)
            tup = it.get("tup")
            tup = None if tup is None else tup if tup in ("start", "stop", "both") else True
            if it["rest"]:
                xs.append(_note_xml(None, dur, False, staff, voice, flats, False, False, None, it["typ"], it["dots"], tup))
            else:
                ps = it["ps"]
                for j, pitch in enumerate(ps):
                    lyr = letter(pitch, flats) if letters and it["first"] and j == len(ps) - 1 else None
                    xs.append(_note_xml(pitch, dur, j > 0, staff, voice, flats, not it["last"], not it["first"], lyr,
                                        it["typ"], it["dots"], tup, it.get("beams")))
        out.append(xs)
    return out


def _harmony_xml(lab):
    root = lab[:-1] if lab.endswith("m") else lab
    minor = lab.endswith("m")
    step = root[0]
    alter = 1 if "#" in root else -1 if "b" in root[1:] else 0
    return (f"<harmony><root><root-step>{step}</root-step>{f'<root-alter>{alter}</root-alter>' if alter else ''}</root>"
            f"<kind text=\"{'m' if minor else ''}\">{'minor' if minor else 'major'}</kind></harmony>")


def pickup_beats(notes, origin, bpb):
    """A song that starts late in its first bar starts with a short pickup bar, as printed music does.
    Returns how many beats into bar 1 the sheet starts (0 = a full first bar)."""
    if not notes:
        return 0
    first = int(round((min(n["beat"] for n in notes) - origin) * U))
    bar_u = int(bpb) * U
    return first / U if (bar_u // 2 <= first < bar_u and first % U == 0) else 0


def musicxml(title, notes, chords, origin, bpb, bpm, fifths, flats, letters=True, meter=None):
    """notes: dicts with pitch/beat/dur/hand (beats as counted in the song). chords: list of (beat, label)."""
    num, den, bpb, beat_ql, kind = _meter_of(meter, bpb)
    bar_u = bpb * U
    bar = _Bar(bar_u, beat_ql, kind, bpb)
    last = max([n["beat"] + n["dur"] for n in notes] + [origin + bpb])
    total_bars = max(1, math.ceil((last - origin) * U / bar_u))
    rh = _events(notes, origin, "R")
    lh = _events(notes, origin, "L")
    pickup = int(round(pickup_beats(notes, origin, bpb) * U))
    bounds = [(max(pickup, k * bar_u), (k + 1) * bar_u) for k in range(total_bars)]
    harm = {}
    for b, lab in chords:
        pos = int(round((b - origin) * U))
        if pickup <= pos < total_bars * bar_u:
            harm[pos] = _harmony_xml(lab)
    r_meas = _staff_measures(rh, bounds, bar, 1, 1, flats, letters, num, den, harm)
    two = bool(lh)
    l_meas = _staff_measures(lh, bounds, bar, 2, 5, flats, False, num, den) if two else None
    x = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">',
         '<score-partwise version="4.0">',
         f"<work><work-title>{escape(title)}</work-title></work>",
         '<part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>',
         '<part id="P1">']
    unit = {1.0: ("quarter", 0), 0.5: ("eighth", 0), 1.5: ("quarter", 1)}[beat_ql]
    for m, (m0, m1) in enumerate(bounds):
        num_attr = f'number="{m if pickup else m + 1}"' + (' implicit="yes"' if pickup and m == 0 else "")
        x.append(f"<measure {num_attr}>")
        if m == 0:
            x.append(f"<attributes><divisions>{DIV}</divisions><key><fifths>{fifths}</fifths></key>"
                     f"<time><beats>{num}</beats><beat-type>{den}</beat-type></time>"
                     + ("<staves>2</staves><clef number=\"1\"><sign>G</sign><line>2</line></clef><clef number=\"2\"><sign>F</sign><line>4</line></clef>"
                        if two else "<clef><sign>G</sign><line>2</line></clef>") + "</attributes>")
            q_bpm = bpm * beat_ql
            x.append(f'<direction placement="above"><direction-type><metronome><beat-unit>{unit[0]}</beat-unit>' + ("<beat-unit-dot/>" if unit[1] else "") +
                     f"<per-minute>{int(round(bpm))}</per-minute></metronome></direction-type><sound tempo=\"{round(q_bpm, 1)}\"/></direction>")
        if two:
            x.extend(r_meas[m])
            x.append(f"<backup><duration>{int(round((m1 - m0) * beat_ql / U * DIV))}</duration></backup>")
            x.extend(l_meas[m])
        else:
            x.extend(e.replace("<staff>1</staff>", "") for e in r_meas[m])
        x.append("</measure>")
    x.append("</part></score-partwise>")
    return "\n".join(x)


def midi_bytes(notes, bpm, path):
    pm = pretty_midi.PrettyMIDI(initial_tempo=bpm)
    for hand, name in (("R", "Right hand"), ("L", "Left hand")):
        inst = pretty_midi.Instrument(program=0, name=name)
        for n in notes:
            if n.get("hand", "R") != hand:
                continue
            inst.notes.append(pretty_midi.Note(velocity=int(n.get("vel", 80)), pitch=int(n["pitch"]),
                                               start=float(n["start"]), end=float(max(n["end"], n["start"] + 0.05))))
        pm.instruments.append(inst)
    pm.write(path)
