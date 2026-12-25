"""Learn how published sheet music fills a beat, from the public-domain scores that ship with music21.
Writes server/rhythm_prior.json: for simple beats (a quarter in x/4, an eighth in x/8 when the beat is
an eighth) and compound beats (a dotted quarter in 6/8, 9/8, 12/8), how often each set of onset spots
(on a 12-per-beat grid) appears."""
import json, random, sys, warnings, collections, signal
warnings.filterwarnings("ignore")
from pathlib import Path
from music21 import corpus, meter, stream
random.seed(7)
G = 12
cnt = {"simple": collections.Counter(), "compound": collections.Counter()}
dur_cnt = {"simple": collections.Counter(), "compound": collections.Counter()}
pieces = {"simple": 0, "compound": 0}
paths = []
for comp in ["bach", "mozart", "beethoven", "haydn", "joplin", "schumann", "schubert", "handel", "chopin"]:
    paths += [(p, None) for p in corpus.getComposer(comp) if str(p).endswith((".mxl", ".xml", ".krn"))]
abc = [p for p in corpus.getPaths() if str(p).endswith(".abc") and any(k in str(p) for k in ("ryansMammoth", "airdsAirs", "oneills1850"))]
random.shuffle(paths); paths = paths[:220]
abc_items = []
for p in abc:
    abc_items.append((p, "opus"))
random.shuffle(abc_items)

class TO(Exception): pass
def _alarm(*a): raise TO()
signal.signal(signal.SIGALRM, _alarm)

def scores_of(p, kind):
    signal.alarm(40)
    try:
        s = corpus.parse(p)
    finally:
        signal.alarm(0)
    if isinstance(s, stream.Opus):
        return list(s.scores)[:40]
    return [s]

def add_score(s):
    tss = s.recurse().getElementsByClass(meter.TimeSignature)
    if not tss: return
    ts = tss[0]
    if len(set(t.ratioString for t in tss)) > 1: return
    num, den = ts.numerator, ts.denominator
    if den == 8 and num in (6, 9, 12): kind, beat_ql = "compound", 1.5
    elif den == 4 and num in (2, 3, 4): kind, beat_ql = "simple", 1.0
    elif den == 8 and num == 3: kind, beat_ql = "simple", 0.5
    elif den == 2 and num in (2,): kind, beat_ql = "simple", 1.0
    else: return
    for part in s.parts:
        on = collections.defaultdict(set)
        for n in part.flatten().notesAndRests:
            if n.isRest or n.quarterLength == 0: continue
            if n.tie is not None and n.tie.type in ("stop", "continue"): continue
            off = float(n.offset) / beat_ql
            b = int(off + 1e-6); slot = round((off - b) * G)
            if slot >= G: b += 1; slot = 0
            on[b].add(slot)
            d = round(float(n.quarterLength) / beat_ql * G)
            dur_cnt[kind][d] += 1
        if not on: continue
        lo, hi = min(on), max(on)
        for b in range(lo, hi + 1):
            cnt[kind][",".join(map(str, sorted(on.get(b, set()))))] += 1
    pieces[kind] += 1

n = 0
for p, _ in abc_items[:60] + paths:
    try:
        for s in scores_of(p, None): add_score(s); n += 1
    except Exception as e:
        print("skip", p, repr(e)[:80], file=sys.stderr)
    print(n, pieces, file=sys.stderr, flush=True)
    if pieces["compound"] > 500 and pieces["simple"] > 900: break
out = {"grid": G, "pieces": pieces,
       "patterns": {k: dict(v.most_common(400)) for k, v in cnt.items()},
       "durations": {k: dict(v.most_common(40)) for k, v in dur_cnt.items()}}
Path(__file__).resolve().parent.parent.joinpath("server/rhythm_prior.json").write_text(json.dumps(out, indent=0))
print("pieces", pieces)
for k in cnt: print(k, cnt[k].most_common(25))
