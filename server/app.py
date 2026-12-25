"""Notebeam API: jobs in, piano notes out."""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import threading
import time
import traceback
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("KEYNOTES_DATA", ROOT / "data"))
JOBS = DATA / "jobs"
JOBS.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = 95 * 1024 * 1024
MAX_SECONDS = float(os.environ.get("KEYNOTES_MAX_SECONDS", 420))
PER_IP_PER_HOUR = int(os.environ.get("KEYNOTES_RATE", 12))

app = FastAPI(title="Notebeam")
_q: "queue.Queue[str]" = queue.Queue()
_state: dict[str, dict] = {}
_lock = threading.Lock()
_hits: dict[str, list[float]] = {}


# ---------------------------------------------------------------- job state

def _meta_path(jid):
    return JOBS / jid / "job.json"


def _save(jid, **kw):
    with _lock:
        st = _state.setdefault(jid, {})
        st.update(kw)
        st["updated"] = time.time()
        _meta_path(jid).write_text(json.dumps(st))
    return st


def _load(jid):
    if not re.fullmatch(r"[a-f0-9]{12}", jid or ""):
        return None
    with _lock:
        if jid in _state:
            return dict(_state[jid])
    p = _meta_path(jid)
    if p.exists():
        st = json.loads(p.read_text())
        if st.get("status") in ("queued", "working"):
            st["status"] = "error"
            st["error"] = "The server restarted while this was running. Please try again."
        _state[jid] = st
        return dict(st)
    return None


def _queue_position(jid):
    with _lock:
        waiting = [k for k, v in _state.items() if v.get("status") == "queued"]
    waiting.sort(key=lambda k: _state[k].get("created", 0))
    return waiting.index(jid) + 1 if jid in waiting else 0


# ---------------------------------------------------------------- download

class FriendlyError(Exception):
    pass


def _clean_title(title: str) -> str:
    title = re.sub(r"(^|\s)#\S+", " ", title)
    title = re.sub(r"\s*[\(\[][^\)\]]*(official|video|audio|lyric|remaster|4k|hd|mv)[^\)\]]*[\)\]]", "", title, flags=re.I)
    title = next((p for p in (x.strip() for x in title.split("|")) if p), title)
    title = re.sub(r"\s+-\s+(4k\s+|hd\s+|full\s+)*(video|lyric(al)?|audio)(\s+song)?\s*$", "", title, flags=re.I)
    title = re.sub(r"\s+(official\s+)?(music\s+)?video\s*$", "", title, flags=re.I)
    title = re.sub(r"\s+", " ", title).strip(" |-·") or "Video"
    return title[:90]


def _download(url: str, dest: Path):
    import yt_dlp

    opts = {
        "outtmpl": str(dest / "source.%(ext)s"),
        "format": "bv*[height<=480][ext=mp4]+ba[ext=m4a]/b[height<=480][ext=mp4]/bv*[height<=480]+ba/b[height<=480]/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "max_filesize": MAX_UPLOAD,
        "socket_timeout": 20,
        "retries": 2,
    }
    cookies = os.environ.get("KEYNOTES_COOKIES")
    if cookies and Path(cookies).exists():
        opts["cookiefile"] = cookies
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info.get("_type") == "playlist":
                entries = [e for e in (info.get("entries") or []) if e]
                if not entries:
                    raise FriendlyError("That link has no video in it.")
                info = entries[0]
                url = info.get("webpage_url") or info.get("url")
            dur = info.get("duration") or 0
            if dur and dur > MAX_SECONDS + 600:
                raise FriendlyError(f"That video is {int(dur // 60)} minutes long. Notebeam does up to {int(MAX_SECONDS // 60)} minutes, so try a shorter one.")
            ydl.process_ie_result(info, download=True)  # reuse what we just looked up (no second round trip)
    except FriendlyError:
        raise
    except Exception as e:  # yt-dlp errors
        msg = str(e)
        low = msg.lower()
        if "private" in low:
            raise FriendlyError("That video is private, so Notebeam can't open it.")
        if "unavailable" in low or "404" in low or "not found" in low or "does not exist" in low:
            raise FriendlyError("I couldn't find a video at that link. Check it's copied fully and the video is still up.")
        if "unsupported url" in low or "no video formats" in low or "no media" in low and "instagram" not in low:
            raise FriendlyError("That link isn't a video Notebeam can open. Try YouTube, TikTok, Instagram, or a direct video link.")
        raise FriendlyError("BLOCKED")
    files = sorted(dest.glob("source.*"))
    if not files:
        raise FriendlyError("BLOCKED")
    title = _clean_title(info.get("title") or info.get("description") or "Video")
    thumb = info.get("thumbnail")
    return files[0], title, thumb


# ---------------------------------------------------------------- worker

def _worker():
    from .pipeline import process
    while True:
        jid = _q.get()
        st = _load(jid)
        jdir = JOBS / jid
        try:
            _save(jid, status="working", progress=0.01, step="Getting the video")
            src = None
            if st.get("url"):
                _save(jid, step="Downloading the video")
                src, title, thumb = _download(st["url"], jdir)
                _save(jid, title=title, thumb=thumb)
            else:
                src = next(jdir.glob("source.*"))
            _save(jid, media=src.name)
            res = process(src, jdir, kind=st.get("kind", "auto"), title=_load(jid).get("title") or "Video",
                          progress=lambda p, m: _save(jid, progress=round(0.05 + 0.95 * p, 3), step=m))
            for f in ("audio.wav", "vocals.wav", "accomp.wav"):
                (jdir / f).unlink(missing_ok=True)
            _save(jid, status="done", progress=1.0, step="Done", kind=res["kind"])
        except FriendlyError as e:
            code = str(e)
            if code == "BLOCKED":
                _save(jid, status="error", error="Some sites (often Instagram and YouTube) block downloads.", blocked=True)
            else:
                _save(jid, status="error", error=code)
        except ValueError as e:
            _save(jid, status="error", error=str(e))
        except Exception:
            traceback.print_exc()
            _save(jid, status="error", error="Something went wrong while listening to this video. Please try another one.")
        finally:
            _q.task_done()


threading.Thread(target=_worker, daemon=True).start()


# ---------------------------------------------------------------- helpers

def _rate_ok(ip):
    now = time.time()
    hits = [t for t in _hits.get(ip, []) if now - t < 3600]
    _hits[ip] = hits
    if len(hits) >= PER_IP_PER_HOUR:
        return False
    hits.append(now)
    return True


def _client_ip(req: Request):
    return (req.headers.get("cf-connecting-ip") or req.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (req.client.host if req.client else "?"))


def _norm_url(u: str) -> str:
    u = u.strip()
    m = re.search(r"(?:youtube\.com/(?:watch\?v=|shorts/|embed/|live/)|youtu\.be/)([\w-]{11})", u)
    if m:
        return "yt:" + m.group(1)
    u = re.sub(r"[?#].*$", "", u) if any(h in u for h in ("instagram.com", "tiktok.com")) else u
    return u.rstrip("/")


def _public(st, jid):
    out = {k: st.get(k) for k in ("status", "progress", "step", "error", "blocked", "title", "thumb", "kind", "media")}
    out["id"] = jid
    if st.get("status") == "queued":
        out["position"] = _queue_position(jid)
    return out


def _find_cached(key):
    idx = DATA / "cache.json"
    if not idx.exists():
        return None
    cache = json.loads(idx.read_text())
    jid = cache.get(key)
    if jid:
        st = _load(jid)
        if st and st.get("status") == "done" and (JOBS / jid / "result.json").exists():
            return jid
    return None


def _remember(key, jid):
    idx = DATA / "cache.json"
    with _lock:
        cache = json.loads(idx.read_text()) if idx.exists() else {}
        cache[key] = jid
        idx.write_text(json.dumps(cache))


# ---------------------------------------------------------------- routes

@app.post("/api/jobs")
async def create_job(request: Request, url: str = Form(""), kind: str = Form("auto"), file: UploadFile | None = File(None)):
    kind = kind if kind in ("auto", "song", "piano") else "auto"
    url = (url or "").strip()
    if not url and not file:
        raise HTTPException(400, "Paste a link or drop a video.")
    if url and not re.match(r"^https?://", url):
        raise HTTPException(400, "That doesn't look like a link. It should start with https://")

    jid = uuid.uuid4().hex[:12]
    jdir = JOBS / jid
    jdir.mkdir(parents=True)
    if file:
        ext = Path(file.filename or "video.mp4").suffix.lower()[:6] or ".mp4"
        dst = jdir / f"source{ext}"
        h = hashlib.sha1()
        size = 0
        with dst.open("wb") as f:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    shutil.rmtree(jdir, ignore_errors=True)
                    raise HTTPException(413, "That file is too big. Keep it under 95 MB (a 5-minute phone video is usually fine).")
                h.update(chunk)
                f.write(chunk)
        key = f"file:{h.hexdigest()}:{kind}"
        title = re.sub(r"[_-]+", " ", Path(file.filename or "My video").stem).strip()[:90] or "My video"
    else:
        key = f"{_norm_url(url)}:{kind}"
        title = None

    cached = _find_cached(key)
    if cached:
        shutil.rmtree(jdir, ignore_errors=True)
        return _public(_load(cached), cached)

    if not _rate_ok(_client_ip(request)):
        shutil.rmtree(jdir, ignore_errors=True)
        raise HTTPException(429, "You've made a lot of songs this hour! Take a break and try again soon.")

    _save(jid, status="queued", progress=0, step="Waiting in line", url=url or None, kind=kind, title=title,
           created=time.time(), key=key)
    _remember(key, jid)
    _q.put(jid)
    return _public(_load(jid), jid)


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    st = _load(jid)
    if not st:
        raise HTTPException(404, "I couldn't find that song. It may have been cleared.")
    out = _public(st, jid)
    if st.get("status") == "done":
        out["result"] = json.loads((JOBS / jid / "result.json").read_text())
    return out


@app.get("/api/jobs/{jid}/media")
def get_media(jid: str):
    st = _load(jid)
    if not st or not st.get("media"):
        raise HTTPException(404)
    return FileResponse(JOBS / jid / st["media"])


@app.get("/api/jobs/{jid}/poster.jpg")
def get_poster(jid: str):
    """A still from the middle of the video, for song cards (made once, then kept)."""
    st = _load(jid)
    if not st or not st.get("media") or not re.fullmatch(r"[0-9a-f]{12}", jid):
        raise HTTPException(404)
    out = JOBS / jid / "poster.jpg"
    if not out.exists():
        src = JOBS / jid / st["media"]
        dur = 0.0
        try:
            dur = json.loads((JOBS / jid / "result.json").read_text()).get("duration", 0) or 0
        except Exception:
            pass
        import subprocess
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{max(0.0, dur * 0.3):.1f}", "-i", str(src),
                        "-frames:v", "1", "-vf", "thumbnail=90,scale=480:-2", "-q:v", "4", str(out)], timeout=30)
        if not out.exists():
            raise HTTPException(404)
    return FileResponse(out, headers={"Cache-Control": "public, max-age=86400"})


def _result(jid):
    st = _load(jid)
    p = JOBS / jid / "result.json"
    if not st or not p.exists():
        raise HTTPException(404)
    return json.loads(p.read_text())


def _safe_name(s):
    return re.sub(r"[^\w\- ]+", "", s or "notes").strip()[:60] or "notes"


@app.get("/api/jobs/{jid}/sheet")
def get_sheet(jid: str, level: str = "easy", shift: int = 0, letters: int = 1, download: int = 0):
    from .pipeline import render_files
    res = _result(jid)
    if level not in res["levels"]:
        raise HTTPException(400)
    shift = max(-12, min(12, shift))
    xml = render_files(res, level, shift, bool(letters), "xml")
    headers = {"Cache-Control": "public, max-age=3600"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{_safe_name(res["title"])} ({level}).musicxml"'
    return Response(xml, media_type="application/vnd.recordare.musicxml+xml", headers=headers)


@app.get("/api/jobs/{jid}/midi")
def get_midi(jid: str, level: str = "full", shift: int = 0):
    from . import notation as N
    res = _result(jid)
    if level not in res["levels"]:
        raise HTTPException(400)
    shift = max(-12, min(12, shift))
    notes = [{"pitch": n["p"] + shift, "start": n["s"], "end": n["e"], "hand": n["h"], "vel": n["v"]} for n in res["levels"][level]]
    path = JOBS / jid / f"out_{level}_{shift}.mid"
    N.midi_bytes(notes, res["bpm"] * (res.get("meter") or {}).get("beatQl", 1.0), str(path))
    return FileResponse(path, media_type="audio/midi", filename=f"{_safe_name(res['title'])} ({level}).mid")


# ---------------------------------------------------------------- sheet music PDF
# Made here (headless Chromium prints web/sheet-print.html), so phones just download an ordinary file:
# no in-browser PDF building, which iPhone Safari and in-app browsers (Instagram, Snapchat…) often block.
PDF_VER = 2
_pdf_lock = threading.Lock()
_CHROME = Path.home() / "Library/Caches/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-mac-arm64/chrome-headless-shell"


def _make_pdf(jid: str, shift: int, letters: int, out: Path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        kw = {"executable_path": str(_CHROME)} if _CHROME.exists() else {}
        b = p.chromium.launch(**kw)
        try:
            pg = b.new_page(viewport={"width": 794, "height": 1123})
            pg.goto(f"http://127.0.0.1:8765/sheet-print.html?s={jid}&shift={shift}&letters={letters}", timeout=60000)
            pg.wait_for_function("window.__pages || window.__err", timeout=120000)
            err = pg.evaluate("window.__err")
            if err:
                raise RuntimeError(err)
            tmp = out.with_suffix(".tmp")
            pg.pdf(path=str(tmp), format="A4", print_background=True, prefer_css_page_size=True,
                   margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
            tmp.replace(out)
        finally:
            b.close()


@app.get("/api/jobs/{jid}/sheet.pdf")
def get_sheet_pdf(jid: str, shift: int = 0, letters: int = 0, dl: int = 1, warm: int = 0):
    from urllib.parse import quote
    res = _result(jid)
    if "full" not in res["levels"]:
        raise HTTPException(400)
    shift = max(-12, min(12, shift)); letters = 1 if letters else 0
    src = JOBS / jid / "result.json"
    out = JOBS / jid / f"sheet_v{PDF_VER}_{shift}_{letters}.pdf"
    with _pdf_lock:
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            try:
                _make_pdf(jid, shift, letters, out)
            except Exception:
                traceback.print_exc()
                raise HTTPException(500, "Couldn't make the PDF")
    if warm:
        return Response(status_code=204)
    name = f"{_safe_name(res['title'])} - piano sheet music.pdf"
    ascii_name = name.encode("ascii", "ignore").decode().strip() or "piano sheet music.pdf"
    kind = "attachment" if dl else "inline"
    return FileResponse(out, media_type="application/pdf", headers={
        "Content-Disposition": f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-cache",
    })


SAMPLE_IDS = {"2e71142ead88", "c736f9343e59", "811d0519671a"}


@app.get("/api/fresh")
def fresh():
    """Retired: it showed everyone the songs other people had made. Kept (always empty) for old open tabs."""
    return []


# ---------------------------------------------------------------- feedback (no names, no emails, no IPs kept)
FEEDBACK = DATA / "feedback.jsonl"
_KEYFILE = DATA / "feedback_key.txt"
if not _KEYFILE.exists():
    _KEYFILE.write_text(uuid.uuid4().hex[:16])
FEEDBACK_KEY = _KEYFILE.read_text().strip()
_fb_hits: dict[str, list[float]] = {}


@app.post("/api/feedback")
async def post_feedback(request: Request):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400)
    face = body.get("face")
    if face not in ("love", "ok", "meh"):
        raise HTTPException(400)
    ip = _client_ip(request)
    now = time.time()
    hits = [t for t in _fb_hits.get(ip, []) if now - t < 3600]
    if len(hits) >= 20:
        raise HTTPException(429, "Thanks! That's plenty for now.")
    _fb_hits[ip] = hits + [now]
    text = re.sub(r"\s+", " ", str(body.get("text") or "")).strip()[:300]
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email removed]", text)
    text = re.sub(r"\+?\d[\d\s().-]{7,}\d", "[number removed]", text)
    job = body.get("job") if re.fullmatch(r"[a-f0-9]{12}", str(body.get("job") or "")) else None
    row = {"t": time.strftime("%Y-%m-%d %H:%M"), "face": face, "text": text, "job": job,
           "level": str(body.get("level") or "")[:8], "where": str(body.get("where") or "")[:12],
           "device": "phone" if re.search(r"Mobi|Android|iPhone", request.headers.get("user-agent", "")) else
                     "tablet" if re.search(r"iPad|Tablet", request.headers.get("user-agent", "")) else "computer"}
    if job:
        try:
            row["song"] = (_load(job) or {}).get("title")
        except Exception:
            pass
    with _lock:
        with FEEDBACK.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"ok": True}


@app.get("/api/feedback")
def get_feedback(key: str = ""):
    if key != FEEDBACK_KEY:
        raise HTTPException(404)
    rows = [json.loads(l) for l in FEEDBACK.read_text().splitlines() if l.strip()] if FEEDBACK.exists() else []
    return rows[::-1]


@app.get("/api/health")
def health(response: Response):
    response.headers["Access-Control-Allow-Origin"] = "*"  # the fixed link page checks this
    return {"ok": True, "queue": _q.qsize()}


app.mount("/", StaticFiles(directory=str(ROOT / "web"), html=True), name="web")
