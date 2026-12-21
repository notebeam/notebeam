"""Write MusicXML (grand staff, chord symbols, optional letter names) and MIDI."""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

import pretty_midi

STEPS_SHARP = [("C", 0), ("C", 1), ("D", 0), ("D", 1), ("E", 0), ("F", 0), ("F", 1), ("G", 0), ("G", 1), ("A", 0), ("A", 1), ("B", 0)]
STEPS_FLAT = [("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0), ("G", -1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0)]
DUR_TYPES = {16: ("whole", 0), 12: ("half", 1), 8: ("half", 0), 6: ("quarter", 1), 4: ("quarter", 0), 3: ("eighth", 1), 2: ("eighth", 0), 1: ("16th", 0)}
PIECES = [16, 12, 8, 6, 4, 3, 2, 1]
DIV = 4  # divisions per quarter -> 16th grid


def spell(midi: int, flats: bool):
    step, alter = (STEPS_FLAT if flats else STEPS_SHARP)[midi % 12]
    octave = midi // 12 - 1
    return step, alter, octave


def letter(midi: int, flats: bool) -> str:
    step, alter, _ = spell(midi, flats)
    return step + ("#" if alter == 1 else "b" if alter == -1 else "")


def _split_len(n16: int, pos16: int):
    """Split a length (in 16ths) into notatable pieces, aligning to beats where possible."""
    out = []
    while n16 > 0:
        for p in PIECES:
            if p <= n16:
                # avoid a dotted value starting off-beat when a plain one works
                if p in (12, 6, 3) and pos16 % 4 != 0 and n16 != p:
                    continue
                out.append(p)
                n16 -= p
                pos16 += p
                break
    return out


def _events(notes, origin: float, bpb: int, hand: str):
    """Group a hand's notes into (start16, len16, [pitches]) monophonic chord events."""
    hn = [n for n in notes if n.get("hand", "R") == hand]
    by_start = {}
    for n in hn:
        s = int(round((n["beat"] - origin) * DIV))
        d = max(1, int(round(n["dur"] * DIV)))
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


def _note_xml(pitch, length, chord, staff, voice, flats, tie_start, tie_stop, lyric, typ, dots):
    x = ["<note>"]
    if chord:
        x.append("<chord/>")
    if pitch is None:
        x.append("<rest/>")
    else:
        step, alter, octave = spell(pitch, flats)
        x.append(f"<pitch><step>{step}</step>{f'<alter>{alter}</alter>' if alter else ''}<octave>{octave}</octave></pitch>")
    x.append(f"<duration>{length}</duration>")
    if tie_stop:
        x.append('<tie type="stop"/>')
    if tie_start:
        x.append('<tie type="start"/>')
    x.append(f"<voice>{voice}</voice><type>{typ}</type>" + "<dot/>" * dots)
    if staff:
        x.append(f"<staff>{staff}</staff>")
    if tie_start or tie_stop:
        t = "".join([f'<tied type="stop"/>' if tie_stop else "", f'<tied type="start"/>' if tie_start else ""])
        x.append(f"<notations>{t}</notations>")
    if lyric:
        x.append(f'<lyric number="1"><syllabic>single</syllabic><text>{escape(lyric)}</text></lyric>')
    x.append("</note>")
    return "".join(x)


def _staff_measures(events, n_measures, bar16, staff, voice, flats, letters, harmonies=None):
    """Returns list (per measure) of xml strings for one staff. harmonies: {abs16: xml} placed before the element at that spot."""
    out = [[] for _ in range(n_measures)]
    harmonies = dict(harmonies or {})
    cuts = sorted(harmonies)
    # Build a timeline of segments per measure: (start, len, pitches or None)
    cursor = 0
    timeline = []
    for s, d, ps in events:
        if s > cursor:
            timeline.append((cursor, s - cursor, None))
        timeline.append((s, d, ps))
        cursor = s + d
    end = n_measures * bar16
    if cursor < end:
        timeline.append((cursor, end - cursor, None))
    for s, d, ps in timeline:
        pos = s
        remaining = d
        first = True
        while remaining > 0:
            m = pos // bar16
            if m >= n_measures:
                break
            in_bar = min(remaining, (m + 1) * bar16 - pos)
            nxt = next((c for c in cuts if pos < c < pos + in_bar), None)
            if nxt is not None:
                in_bar = nxt - pos
            pieces = _split_len(in_bar, pos % bar16)
            for i, p in enumerate(pieces):
                if pos in harmonies:
                    out[m].append(harmonies.pop(pos))
                typ, dots = DUR_TYPES[p]
                last_piece = (remaining - p) <= 0
                if ps is None:
                    if p == bar16 and in_bar == bar16:
                        out[m].append(f'<note><rest measure="yes"/><duration>{p}</duration><voice>{voice}</voice><staff>{staff}</staff></note>')
                    else:
                        out[m].append(_note_xml(None, p, False, staff, voice, flats, False, False, None, typ, dots))
                else:
                    for j, pitch in enumerate(ps):
                        lyr = None
                        if letters and first and j == len(ps) - 1:
                            lyr = letter(pitch, flats)
                        out[m].append(_note_xml(pitch, p, j > 0, staff, voice, flats, not last_piece, not first, lyr, typ, dots))
                first = False
                remaining -= p
                pos += p
    return out


def _harmony_xml(lab):
    root = lab[:-1] if lab.endswith("m") else lab
    minor = lab.endswith("m")
    step = root[0]
    alter = 1 if "#" in root else -1 if "b" in root[1:] else 0
    return (f"<harmony><root><root-step>{step}</root-step>{f'<root-alter>{alter}</root-alter>' if alter else ''}</root>"
            f"<kind text=\"{'m' if minor else ''}\">{'minor' if minor else 'major'}</kind></harmony>")


def musicxml(title, notes, chords, origin, bpb, bpm, fifths, flats, letters=True):
    """notes: dicts with pitch/beat/dur/hand. chords: list of (beat, label)."""
    bar16 = bpb * DIV
    last = max([n["beat"] + n["dur"] for n in notes] + [origin + bpb])
    n_measures = max(1, math.ceil((last - origin) * DIV / bar16))
    rh = _events(notes, origin, bpb, "R")
    lh = _events(notes, origin, bpb, "L")
    harm = {}
    for b, lab in chords:
        pos = int(round((b - origin) * DIV))
        if 0 <= pos < n_measures * bar16:
            harm[pos] = _harmony_xml(lab)
    r_meas = _staff_measures(rh, n_measures, bar16, 1, 1, flats, letters, harm)
    two = bool(lh)
    l_meas = _staff_measures(lh, n_measures, bar16, 2, 5, flats, False) if two else None
    x = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">',
         '<score-partwise version="4.0">',
         f"<work><work-title>{escape(title)}</work-title></work>",
         '<part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>',
         '<part id="P1">']
    for m in range(n_measures):
        x.append(f'<measure number="{m + 1}">')
        if m == 0:
            x.append(f"<attributes><divisions>{DIV}</divisions><key><fifths>{fifths}</fifths></key>"
                     f"<time><beats>{bpb}</beats><beat-type>4</beat-type></time>"
                     + ("<staves>2</staves><clef number=\"1\"><sign>G</sign><line>2</line></clef><clef number=\"2\"><sign>F</sign><line>4</line></clef>"
                        if two else "<clef><sign>G</sign><line>2</line></clef>") + "</attributes>")
            x.append(f'<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit>'
                     f"<per-minute>{int(round(bpm))}</per-minute></metronome></direction-type><sound tempo=\"{int(round(bpm))}\"/></direction>")
        if two:
            x.extend(r_meas[m])
            x.append(f"<backup><duration>{bar16}</duration></backup>")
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
