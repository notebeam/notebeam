"""Run the kids' real songs through the new rhythm steps (heavy models cached) and report meter/tempo/readability."""
import os, sys, json, hashlib, pickle, warnings, io, contextlib
warnings.filterwarnings("ignore")
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from server import pipeline as P
C = HERE / "cache"; C.mkdir(exist_ok=True)

def cache(fn, tag):
    def wrap(*a, **k):
        key = hashlib.md5(open(a[0], "rb").read() if isinstance(a[0], (str, Path)) else np.asarray(a[0]).tobytes()[:2_000_000]).hexdigest()[:16]
        f = C / f"{tag}_{key}.pkl"
        if f.exists(): return pickle.loads(f.read_bytes())
        r = fn(*a, **k); f.write_bytes(pickle.dumps(r)); return r
    return wrap
P.separate = cache(P.separate, "sep")
P.transcribe_piano = cache(P.transcribe_piano, "tk")
P.sung_notes = cache(P.sung_notes, "bp")

# what published sheets use (facts from the publishers' listings); None = not checked
EXPECT = {
    "19e5d8e55a3a": ("Shape of You", "4/4", 96),
    "3a08afe1ca25": ("Perfect", "12/8", 63),
    "811d0519671a": ("Never Gonna Give You Up", "4/4", 113),
    "2ce590355b8f": ("Baby", "4/4", 65),
    "c736f9343e59": ("Für Elise", "3/8", None),
}

def run(jid):
    job = json.loads((ROOT / "data/jobs" / jid / "job.json").read_text())
    old = json.loads((ROOT / "data/jobs" / jid / "result.json").read_text())
    src = ROOT / "data/jobs" / jid / "source.mp4"
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        res = P.process(src, HERE / "work_real" / jid, kind=old["kind"], title=old["title"])
    xml = P.render_files(res, "full", 0, False, "xml")
    (HERE / "out" / f"real_{jid}.musicxml").write_text(xml)
    m = res["meter"]
    import re
    notes = re.findall(r"<note>(.*?)</note>", xml)
    rests = sum("<rest" in n for n in notes)
    ties = xml.count('<tie type="start"/>'); trip = sum("<time-modification>" in n for n in notes)
    bars = xml.count("<measure ")
    exp = EXPECT.get(jid)
    return dict(id=jid, title=old["title"][:30], kind=old["kind"], old=f'{old["beatsPerBar"]}/4 @{old["bpm"]}',
                new=f'{m["num"]}/{m["den"]} @{res["bpm"]}', expect=f"{exp[1]} @{exp[2]}" if exp else "-",
                rests_per_bar=round(rests / bars, 2), ties_per_bar=round(ties / bars, 2), triplet_notes=trip,
                meterlog=[l for l in buf.getvalue().splitlines() if "meter:" in l or (os.environ.get("NB_METER_DEBUG") and "cand" in l)])

if __name__ == "__main__":
    ids = sys.argv[1:] or [d.name for d in sorted((ROOT / "data/jobs").iterdir()) if (d / "result.json").exists() and (d / "source.mp4").exists()]
    for j in ids:
        try: print(json.dumps(run(j), ensure_ascii=False), flush=True)
        except Exception as e: print(j, "ERROR", repr(e), flush=True)
