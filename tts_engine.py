import os
import re
import time
import math
import shutil
import hashlib
import asyncio
import tempfile
import threading
import subprocess
import edge_tts
import pygame
from text_normalizer import clean_and_prepare_text, mask_sentence_dots, unmask_sentence_dots

try:
    import imageio_ffmpeg
except Exception:
    imageio_ffmpeg = None

VOICES = [
    {"id": "roy",   "name": "РОЙ",   "gender": "m", "voice": "ru-RU-DmitryNeural",   "pitch": "-4Hz", "rate_add": -3},
    {"id": "ostin", "name": "ОСТИН", "gender": "m", "voice": "ru-RU-DmitryNeural",   "pitch": "+5Hz", "rate_add": +4},
    {"id": "jane",  "name": "ДЖЕЙН", "gender": "f", "voice": "ru-RU-SvetlanaNeural", "pitch": "-2Hz", "rate_add": -2},
    {"id": "kelly", "name": "КЕЛЛИ", "gender": "f", "voice": "ru-RU-SvetlanaNeural", "pitch": "+6Hz", "rate_add": +4},
]

_DEMO_CACHE = {}
_PREVIEW_CACHE = {}
_PREVIEW_CACHE_LIMIT = 30

_LOOP = None
_LOOP_LOCK = threading.Lock()

_CONC_LEVEL = 4
_COOLDOWN_UNTIL = 0.0
_OK_STREAK = 0
_FAIL_STREAK = 0

_CHUNK_CACHE_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "AUDIO_STUDIO", "chunk_cache")
_CACHE_WRITES = 0

_SENT_SPLIT = re.compile(r"(?<=[.!?…])\s+(?=[А-ЯЁA-Z«\"„(])")

def _get_loop():
    global _LOOP
    with _LOOP_LOCK:
        if _LOOP is None or _LOOP.is_closed():
            _LOOP = asyncio.new_event_loop()
            threading.Thread(target=_LOOP.run_forever, daemon=True).start()
        return _LOOP

def _run_sync(coro, timeout=None):
    fut = asyncio.run_coroutine_threadsafe(coro, _get_loop())
    try:
        return fut.result(timeout)
    except Exception:
        fut.cancel()
        raise

def get_voice_cfg(voice_id: str) -> dict:
    for v in VOICES:
        if v["id"] == voice_id:
            return v
    return VOICES[0]

def _format_rate(speed: float, rate_add: int) -> str:
    pct = int(round((speed - 1.0) * 100)) + rate_add
    pct = max(-45, min(60, pct))
    return f"{pct:+d}%"

def _split_smart_chunks(text: str, max_len: int = 380) -> list[str]:
    clean = clean_and_prepare_text(text)
    if not clean:
        return []
    masked = mask_sentence_dots(clean)
    sentences = [unmask_sentence_dots(s) for s in _SENT_SPLIT.split(masked)]
    chunks, cur = [], ""
    for s in sentences:
        s = s.strip()
        if not s:
            continue
        if len(cur) + len(s) + 1 <= max_len:
            cur = f"{cur} {s}".strip()
        else:
            if cur:
                chunks.append(cur)
            if len(s) <= max_len:
                cur = s
            else:
                for i in range(0, len(s), max_len):
                    chunks.append(s[i:i + max_len])
                cur = ""
    if cur:
        chunks.append(cur)
    return chunks

def _emotion_prosody(chunk: str, base_speed: float, vcfg: dict) -> tuple[str, str]:
    excl = chunk.count("!")
    quest = chunk.count("?")
    dots = chunk.count("…") + chunk.count("...")
    base_p = int(vcfg["pitch"].replace("Hz", "").replace("+", ""))
    r_add = vcfg["rate_add"]
    if excl >= 2:
        r_add += 5
        base_p += 3
    elif dots >= 2 and excl == 0:
        r_add -= 5
        base_p -= 2
    elif quest >= 2:
        base_p += 2
    return _format_rate(base_speed, r_add), f"{base_p:+d}Hz"

def _chunk_key(text: str, voice: str, rate: str, pitch: str) -> str:
    return hashlib.sha1(f"{text}|{voice}|{rate}|{pitch}".encode("utf-8")).hexdigest()

def _cache_path(key: str) -> str:
    return os.path.join(_CHUNK_CACHE_DIR, key + ".mp3")

def _cache_get(key: str, out: str) -> bool:
    p = _cache_path(key)
    try:
        if os.path.exists(p) and os.path.getsize(p) > 128:
            shutil.copyfile(p, out)
            return True
    except Exception:
        pass
    return False

def _cache_put(key: str, src: str):
    global _CACHE_WRITES
    try:
        os.makedirs(_CHUNK_CACHE_DIR, exist_ok=True)
        shutil.copyfile(src, _cache_path(key))
        _CACHE_WRITES += 1
        if _CACHE_WRITES % 300 == 0:
            files = []
            for name in os.listdir(_CHUNK_CACHE_DIR):
                fp = os.path.join(_CHUNK_CACHE_DIR, name)
                try:
                    files.append((os.path.getmtime(fp), fp))
                except OSError:
                    pass
            if len(files) > 6000:
                files.sort()
                for _, fp in files[:len(files) - 4000]:
                    try: os.remove(fp)
                    except OSError: pass
    except Exception:
        pass

def _is_throttle(exc: Exception) -> bool:
    s = str(exc).lower()
    return ("403" in s or "401" in s or "429" in s or "too many" in s
            or "forbidden" in s or "blocked" in s or "unauthorized" in s)

async def _synth_one(text: str, voice: str, rate: str, pitch: str, out: str) -> bool:
    global _CONC_LEVEL, _COOLDOWN_UNTIL, _OK_STREAK, _FAIL_STREAK
    key = _chunk_key(text, voice, rate, pitch)
    if _cache_get(key, out):
        return True
    for attempt in range(5):
        now = time.time()
        if now < _COOLDOWN_UNTIL:
            await asyncio.sleep(min(2.0, _COOLDOWN_UNTIL - now))
        try:
            comm = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch)
            await asyncio.wait_for(comm.save(out), timeout=30.0)
            if os.path.exists(out) and os.path.getsize(out) > 128:
                _cache_put(key, out)
                _FAIL_STREAK = 0
                _OK_STREAK += 1
                if _OK_STREAK > 24 and _CONC_LEVEL < 4:
                    _CONC_LEVEL += 1
                    _OK_STREAK = 0
                return True
        except Exception as exc:
            if _is_throttle(exc):
                _FAIL_STREAK += 1
                _CONC_LEVEL = 1
                _COOLDOWN_UNTIL = max(_COOLDOWN_UNTIL,
                                      time.time() + min(45.0, 4.0 * (2 ** min(_FAIL_STREAK, 4))))
            await asyncio.sleep(min(6.0, 0.8 * (attempt + 1)) + 0.3 * (attempt % 3))
    return False

async def _synth_chunk_resilient(ch: str, voice: str, rate: str, pitch: str, out: str) -> bool:
    if await _synth_one(ch, voice, rate, pitch, out):
        return True
    if len(ch) <= 120:
        return False
    mid = len(ch) // 2
    cut = ch.rfind(" ", 0, mid)
    if cut < 60:
        cut = mid
    tmps = []
    try:
        for part in (ch[:cut], ch[cut:]):
            fd, p = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
            tmps.append(p)
            if not await _synth_one(part, voice, rate, pitch, p):
                return False
        with open(out, "wb") as dst:
            for p in tmps:
                with open(p, "rb") as src:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
        return True
    except Exception:
        return False
    finally:
        for p in tmps:
            try: os.remove(p)
            except OSError: pass

def _concat_mp3_fast(tmp_files: list[str], out_path: str):
    with open(out_path, "wb") as dst:
        for tf in tmp_files:
            with open(tf, "rb") as src:
                shutil.copyfileobj(src, dst, 1024 * 1024)

def _concat_wav_ffmpeg(tmp_files: list[str], out_path: str):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    fd_list, list_path = tempfile.mkstemp(suffix=".txt")
    os.close(fd_list)
    try:
        with open(list_path, "w", encoding="utf-8") as lf:
            for tf in tmp_files:
                safe_p = tf.replace("\\", "/").replace("'", "'\\''")
                lf.write(f"file '{safe_p}'\n")
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
               "-i", list_path, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", out_path]
        subprocess.run(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
            check=True, timeout=240,
        )
    finally:
        try: os.remove(list_path)
        except OSError: pass

def synth_to_file(
    text: str,
    voice_id: str,
    speed: float,
    out_path: str,
    stop_flag=None,
    progress_cb=None,
) -> bool:
    vcfg = get_voice_cfg(voice_id)
    chunks = _split_smart_chunks(text)
    if not chunks:
        return False

    total = len(chunks)
    tmp_files = []
    for _ in chunks:
        fd, tmp_mp3 = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        tmp_files.append(tmp_mp3)

    start_t = time.time()
    conc = max(1, _CONC_LEVEL)
    if progress_cb is not None:
        progress_cb(0.02, total * 1.4 / conc, f"Фрагмент 1 из {total}")

    async def _run_all():
        sem = asyncio.Semaphore(conc)
        done = 0
        failed = []
        lock = asyncio.Lock()

        async def worker(idx: int, ch: str, limiter):
            nonlocal done
            if stop_flag is not None and stop_flag.is_set():
                return
            rate_str, pitch_str = _emotion_prosody(ch, speed, vcfg)
            async with limiter:
                if stop_flag is not None and stop_flag.is_set():
                    return
                await asyncio.sleep(0.12 + 0.1 * (idx % 3))
                ok = await _synth_chunk_resilient(ch, vcfg["voice"], rate_str, pitch_str, tmp_files[idx])
            async with lock:
                if ok:
                    done += 1
                else:
                    failed.append(idx)
                if progress_cb is not None:
                    elapsed = max(0.2, time.time() - start_t)
                    eta = (elapsed / max(1, done)) * (total - done) / conc
                    label = f"Фрагмент {done} из {total}"
                    if time.time() < _COOLDOWN_UNTIL:
                        label = "Пауза анти-троттлинг • " + label
                    progress_cb(done / total, eta, label)

        await asyncio.gather(*(worker(i, c, sem) for i, c in enumerate(chunks)))

        if failed and (stop_flag is None or not stop_flag.is_set()):
            if progress_cb is not None:
                progress_cb(done / total, 10, "Дожимаю проблемные фрагменты…")
            sem1 = asyncio.Semaphore(1)
            await asyncio.gather(*(worker(i, chunks[i], sem1) for i in list(failed)))

    try:
        deadline = 150 + 60 * math.ceil(total / conc)
        _run_sync(_run_all(), timeout=deadline)
        if stop_flag is not None and stop_flag.is_set():
            return False
        if any(not (os.path.exists(tf) and os.path.getsize(tf) > 128) for tf in tmp_files):
            return False

        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        ext = os.path.splitext(out_path)[1].lower()
        if ext == ".wav":
            if imageio_ffmpeg is None:
                return False
            _concat_wav_ffmpeg(tmp_files, out_path)
        else:
            _concat_mp3_fast(tmp_files, out_path)
        return True
    except Exception:
        return False
    finally:
        for tf in tmp_files:
            try: os.remove(tf)
            except OSError: pass

def _cache_put_mem(cache: dict, key, path: str, limit=None):
    cache[key] = path
    if limit is not None:
        while len(cache) > limit:
            old_key = next(iter(cache))
            old_path = cache.pop(old_key)
            try:
                if old_path != path and os.path.exists(old_path):
                    os.remove(old_path)
            except OSError:
                pass

def warm_voice_demos():
    async def _warm():
        sem = asyncio.Semaphore(2)

        async def one(v, sp):
            key = (v["id"], round(sp, 2))
            if key in _DEMO_CACHE and os.path.exists(_DEMO_CACHE[key]):
                return
            fd, path = tempfile.mkstemp(prefix=f"demo_{v['id']}_", suffix=".mp3")
            os.close(fd)
            rate = _format_rate(sp, v["rate_add"])
            async with sem:
                if await _synth_one("Привет! Я твой голос.", v["voice"], rate, v["pitch"], path):
                    _DEMO_CACHE[key] = path
                    return
            try: os.remove(path)
            except OSError: pass

        await asyncio.gather(*(one(v, sp) for v in VOICES for sp in (0.85, 1.0, 1.15)))

    try:
        _run_sync(_warm(), timeout=120)
    except Exception:
        pass
    try:
        if not pygame.mixer.get_init():
            pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
    except Exception:
        pass

class AudioPlayer:
    def __init__(self):
        self._ready = False
        self._last_tmp = None

    def _ensure_init(self):
        if not self._ready:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
            self._ready = True

    def stop(self):
        if self._ready:
            try:
                pygame.mixer.music.stop()
                pygame.mixer.music.unload()
            except Exception:
                pass
        if self._last_tmp and os.path.exists(self._last_tmp):
            try: os.remove(self._last_tmp)
            except OSError: pass
            self._last_tmp = None

    def play_demo_cached(self, voice_id: str, speed: float = 1.0):
        self.stop()
        key = (voice_id, round(speed, 2))
        if key in _DEMO_CACHE and os.path.exists(_DEMO_CACHE[key]):
            self._ensure_init()
            pygame.mixer.music.load(_DEMO_CACHE[key])
            pygame.mixer.music.play()
            return
        self.play_preview("Привет! Я твой голос.", voice_id, speed)

    def play_preview(self, text: str, voice_id: str, speed: float = 1.0, on_ready=None):
        self.stop()
        key = (text, voice_id, round(speed, 2))
        cached = _PREVIEW_CACHE.get(key)
        if cached and os.path.exists(cached):
            self._ensure_init()
            pygame.mixer.music.load(cached)
            pygame.mixer.music.play()
            if on_ready is not None:
                on_ready()
            return

        vcfg = get_voice_cfg(voice_id)
        fd, tmp_mp3 = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        rate_str, pitch_str = _emotion_prosody(text, speed, vcfg)
        try:
            ok = _run_sync(_synth_chunk_resilient(text, vcfg["voice"], rate_str, pitch_str, tmp_mp3), timeout=90)
        except Exception:
            ok = False
        if not ok or not (os.path.exists(tmp_mp3) and os.path.getsize(tmp_mp3) > 128):
            try: os.remove(tmp_mp3)
            except OSError: pass
            return

        if text.strip() == "Привет! Я твой голос.":
            _cache_put_mem(_DEMO_CACHE, (voice_id, round(speed, 2)), tmp_mp3)
        else:
            _cache_put_mem(_PREVIEW_CACHE, key, tmp_mp3, _PREVIEW_CACHE_LIMIT)
        self._ensure_init()
        pygame.mixer.music.load(tmp_mp3)
        pygame.mixer.music.play()
        if on_ready is not None:
            on_ready()
