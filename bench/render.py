"""Play a score on the Salamander piano samples (the same ones the app uses) with a human touch."""
import functools, re
import numpy as np, librosa
from pathlib import Path
SR = 44100
SAMP = Path(__file__).resolve().parent.parent / "web/vendor/salamander"
NAMES = {"C": 0, "D#": 3, "Ds": 3, "F#": 6, "Fs": 6, "A": 9}

@functools.lru_cache(None)
def _bank():
    bank = {}
    for f in SAMP.glob("*.mp3"):
        m = re.match(r"([A-G][#s]?)(\d)", f.stem)
        if not m or m.group(1) not in NAMES: continue
        midi = 12 * (int(m.group(2)) + 1) + NAMES[m.group(1)]
        y, _ = librosa.load(str(f), sr=SR, mono=True)
        bank[midi] = y
    return bank

@functools.lru_cache(4096)
def _tone(pitch, dur_ms):
    bank = _bank(); src = min(bank, key=lambda k: abs(k - pitch))
    y = bank[src]; ratio = 2 ** ((pitch - src) / 12)
    if ratio != 1:
        y = librosa.resample(y, orig_sr=SR, target_sr=int(SR / ratio))
    n = int(SR * dur_ms / 1000); rel = int(0.12 * SR)
    y = y[:n + rel].copy()
    if len(y) > n:
        tail = len(y) - n
        y[n:] *= np.linspace(1, 0, tail) ** 2
    return y

def render(notes, seed=0, out=None):
    """notes: (pitch, start_s, end_s, vel 0-1). Adds timing jitter (+-12 ms) and velocity variation."""
    rng = np.random.default_rng(seed)
    end = max(e for _, _, e, _ in notes) + 1.5
    buf = np.zeros(int(end * SR) + SR)
    for p, s, e, v in notes:
        s = max(0, s + rng.normal(0, 0.008))
        t = _tone(int(p), int(max(60, (e - s) * 1000 * 0.95)))
        i = int(s * SR); buf[i:i + len(t)] += t * v * rng.uniform(0.85, 1.0)
    buf /= np.abs(buf).max() + 1e-9; buf *= 0.8
    if out:
        import soundfile as sf; sf.write(str(out), buf.astype(np.float32), SR)
    return buf
