"""Reference pieces: public-domain scores with the meter/tempo a published edition uses."""
from music21 import corpus, converter, stream, note, chord, meter, tempo

def _load(path, part=None):
    s = corpus.parse(path) if not str(path).startswith('/') else converter.parse(path)
    return s

def _first_opus(s):
    if isinstance(s, stream.Opus):
        return s.scores[0]
    return s

def notes_ql(s, max_ql):
    """(pitch, offset_ql, dur_ql) for all sounding notes, ties merged, up to max_ql."""
    out = []
    flat = s.stripTies().flatten().notes
    for n in flat:
        off = float(n.getOffsetInHierarchy(s)) if False else float(n.offset)
        if off >= max_ql: break
        ps = [p.midi for p in (n.pitches if isinstance(n, chord.Chord) else [n.pitch])]
        for p in ps:
            out.append((p, off, float(n.quarterLength)))
    return out

CASES = [
    # name, corpus path, opus index or tune title, quarter bpm, seconds, add bass (for melody-only tunes)
    dict(name="mozart_k545", path="mozart/k545/movement1_exposition", qbpm=132, secs=40),
    dict(name="maple_leaf", path="joplin/maple_leaf_rag", qbpm=96, secs=40),
    dict(name="mazurka", path="chopin/mazurka06-2", qbpm=126, secs=40),
    dict(name="lindenbaum", path="schubert/Lindenbaum", qbpm=72, secs=40),
    dict(name="chorale", path="bach/bwv66.6", qbpm=80, secs=40),
    dict(name="jig_128", path="ryansMammoth/OffSheGoesJig", qbpm=150, secs=30, bass=True),
    dict(name="rant_68", path="airdsAirs/book1.abc", number=27, qbpm=150, secs=30, bass=True),
    dict(name="waltz_38", path="airdsAirs/book4.abc", number=653, qbpm=75, secs=30, bass=True),
    dict(name="march_24", path="airdsAirs/book1.abc", number=127, qbpm=100, secs=30, bass=True),
    dict(name="oratorio_128", path="bach/bwv248.23-2", qbpm=150, secs=40),
]
