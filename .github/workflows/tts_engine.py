import os
import re
import time
import asyncio
import tempfile
import subprocess
import edge_tts
import pygame
from text_normalizer import clean_and_prepare_text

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

def get_voice_cfg(voice_id: str) -> dict:
    for v in VOICES:
        if v["id"] == voice_id:
            return v
    return VOICES[0]

def _format_rate(speed: float, rate_add: int) -> str:
    pct = int(round((speed - 1.0) * 100)) + rate_add
    pct = max(-45, min(60, pct))
    return f"{pct:+d}%"

def _split_smart_chunks(text: str, max_len: int = 1600) -> list[str]:
    """Разбивает длинный текст на безопасные фрагменты по границам предложений."""
    clean = clean_and_prepare_text(text)
    if not clean:
        return []
    sentences = re.split(r"(?<=[.!?…])\s+", clean)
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
    """Подстраивает темп и высоту тона под интонацию фрагмента (вопрос, крик, напряжение)."""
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

async def _synth_piece_async(text: str, voice_name: str, rate: str, pitch: str, out_mp3: str):
    comm = edge_tts.Communicate(text, voice=voice_name, rate=rate, pitch=pitch)
    await comm.save(out_mp3)

def synth_to_file(
    text: str,
    voice_id: str,
    speed: float,
    out_path: str,
    stop_flag=None,
    progress_cb=None,
    chapter_pause_sec: float = 0.0,
) -> bool:
    """Озвучивает текст в MP3 или WAV с прогрессом и поддержкой остановки."""
    vcfg = get_voice_cfg(voice_id)
    chunks = _split_smart_chunks(text)
    if not chunks:
        return False

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    tmp_files = []
    start_t = time.time()

    try:
        total = len(chunks)
        for idx, ch in enumerate(chunks):
            if stop_flag is not None and stop_flag.is_set():
                return False
            rate_str, pitch_str = _emotion_prosody(ch, speed, vcfg)
            fd, tmp_mp3 = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
            tmp_files.append(tmp_mp3)
            loop.run_until_complete(_synth_piece_async(ch, vcfg["voice"], rate_str, pitch_str, tmp_mp3))

            if progress_cb is not None:
                done = idx + 1
                elapsed = max(0.1, time.time() - start_t)
                eta = (elapsed / done) * (total - done)
                progress_cb(done / total, eta)

        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        ext = os.path.splitext(out_path)[1].lower()

        if ext == ".mp3" and len(tmp_files) == 1 and chapter_pause_sec <= 0.01:
            with open(tmp_files[0], "rb") as src, open(out_path, "wb") as dst:
                dst.write(src.read())
            return True

        # Склейка кусков и конвертация в MP3 или WAV через ffmpeg
        if imageio_ffmpeg is not None:
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            fd_list, list_path = tempfile.mkstemp(suffix=".txt")
            os.close(fd_list)
            try:
                with open(list_path, "w", encoding="utf-8") as lf:
                    for tf in tmp_files:
                        safe_p = tf.replace("\\", "/").replace("'", "'\\''")
                        lf.write(f"file '{safe_p}'\n")
                cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", list_path]
                if ext == ".wav":
                    cmd += ["-ar", "44100", "-ac", "1", out_path]
                else:
                    cmd += ["-c:a", "libmp3lame", "-q:a", "2", out_path]
                subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
                    check=True,
                )
                return True
            finally:
                try: os.remove(list_path)
                except OSError: pass

        # Fallback: прямая байтовая склейка MP3
        with open(out_path, "wb") as dst:
            for tf in tmp_files:
                with open(tf, "rb") as src:
                    dst.write(src.read())
        return True
    finally:
        loop.close()
        for tf in tmp_files:
            try: os.remove(tf)
            except OSError: pass

class AudioPlayer:
    """Встроенный плеер для кнопки ▶ у голосов и предпрослушки выделенного текста."""
    def __init__(self):
        self._ready = False
        self._last_tmp = None

    def _ensure_init(self):
        if not self._ready:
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

    def play_preview(self, text: str, voice_id: str, speed: float = 1.0):
        self.stop()
        fd, tmp_mp3 = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        ok = synth_to_file(text, voice_id, speed, tmp_mp3)
        if not ok:
            try: os.remove(tmp_mp3)
            except OSError: pass
            return
        self._ensure_init()
        self._last_tmp = tmp_mp3
        pygame.mixer.music.load(tmp_mp3)
        pygame.mixer.music.play()

