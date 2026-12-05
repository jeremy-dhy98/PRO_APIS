"""
quote_enhancements.py  -  shared helpers for the three quote-video scripts.

Put this file in the SAME folder as:
    enhanced_wth_bgvid_advanced.py
    spectacular_bgvid_advanced.py
    spectacular_pro.py

What it provides
  1. Voice       : edge-tts first (with real word timings), your existing VoiceRSS
                   voice as the fallback, silent audio as the last resort.
  2. Format      : 9:16 vertical output (1080x1920), scaled from the -q flag you render with.
  3. Readability : dimmed background, bold white words with a dark outline, safe-zone layout.
  4. Pacing      : words appear in sync with the voice, minimum video length, author line, CTA.
  5. Polish      : slow zoom, ping-pong background loop, fade in/out, music bed that
                   ducks under the voice with fade in/out.

Environment variables (all optional)
  VIDEO_FORMAT      vertical (default) | landscape
  EDGE_TTS_ENABLED  1 (default) | 0   -> 0 skips edge-tts and goes straight to VoiceRSS
  EDGE_TTS_VOICE    default en-US-GuyNeural   (try en-US-AndrewNeural, en-GB-RyanNeural, en-US-AriaNeural)
  EDGE_TTS_RATE     default -5%
  EDGE_TTS_PITCH    default +0Hz
  QUOTE_FONT        font family installed on the machine (default: Manim's default font)
  QUOTE_CTA         call to action text (default: "Follow for daily inspiration")
  QUOTE_MIN_SECONDS minimum video length (default 7)
  QUOTE_MUSIC_DIR   folder with background music (default: a folder named "music" next to the scripts)
  QUOTE_RENDER_MODE fast (default) | manim
                    fast : Manim renders ONLY the text on a transparent layer; ffmpeg then does background,
                           dimming, zoom, fades, audio and the final encode (several times quicker).
                    manim: everything is drawn by Manim (old, slow path).
  QUOTE_OUT_FPS     frame rate of the final video in fast mode (default 30)
  QUOTE_BG_SPEED    background footage speed in fast mode (default 0.5 = slow motion, as before)
  QUOTE_CRF         x264 quality in fast mode (default 21, lower = better/bigger)
"""
import asyncio
import logging
import os
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Optional, Sequence, Tuple

import numpy as np
from manim import (
    BLACK, BOLD, DOWN, UP, WHITE, YELLOW, FadeIn, VGroup, Rectangle, Scene, Text, config,
)
from PIL import Image
from pydub import AudioSegment
from pydub.effects import compress_dynamic_range, normalize

WordTiming = Tuple[str, float, float]  # (word, start_seconds, end_seconds) relative to voice start

# ----------------------------------------------------------------------------
# Tunables
# ----------------------------------------------------------------------------
EDGE_ENABLED = os.environ.get("EDGE_TTS_ENABLED", "1").strip().lower() not in ("0", "false", "no")
EDGE_VOICE = os.environ.get("EDGE_TTS_VOICE", "en-US-GuyNeural").strip()
EDGE_RATE = os.environ.get("EDGE_TTS_RATE", "-5%").strip()
EDGE_PITCH = os.environ.get("EDGE_TTS_PITCH", "+0Hz").strip()
QUOTE_FONT = os.environ.get("QUOTE_FONT", "").strip()
CTA_TEXT = os.environ.get("QUOTE_CTA", "Follow for daily inspiration").strip()
MIN_SECONDS = float(os.environ.get("QUOTE_MIN_SECONDS", "7"))
MAX_SECONDS = 90.0
RENDER_MODE = os.environ.get("QUOTE_RENDER_MODE", "fast").strip().lower()
OUT_FPS = int(os.environ.get("QUOTE_OUT_FPS", "30"))
BG_SPEED = float(os.environ.get("QUOTE_BG_SPEED", "0.5"))
CRF = int(os.environ.get("QUOTE_CRF", "21"))
MUSIC_EXTS = (".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".opus")
MUSIC_DIR = os.environ.get("QUOTE_MUSIC_DIR", "").strip() or os.path.join(os.path.dirname(os.path.abspath(__file__)), "music")
_PREVIEW_REQUESTED = False   # remembers -p; Manim's own preview is switched off in fast mode

LEAD_IN = 0.6          # fade from black, voice starts after this
AUTHOR_GAP = 0.25      # pause after the last word before the author appears
AUTHOR_HOLD = 1.0      # author is alone on screen this long before the CTA
CTA_HOLD = 1.6         # CTA time on screen before the fade out
FADE_OUT = 0.5
ZOOM_AMOUNT = 0.07     # 7 % slow push-in over the whole video
DIM_OPACITY = 0.42     # darkness of the overlay that sits on the background
BED_DB = -20.0         # music level (every track is peak-normalised first, so levels are consistent)
BED_DUCK_DB = -6.0     # extra reduction while the voice speaks
SWAP_FPS = 15          # background frame rate (original behaviour)


# ----------------------------------------------------------------------------
# 1. Format
# ----------------------------------------------------------------------------
def apply_vertical_format() -> bool:
    """
    Call once at import time, before the Scene exists.
      * speed settings: no scene-hash caching, no progress bar
      * fast mode: transparent text-only render (ffmpeg composes the rest)
      * 9:16 vertical format, keeping the -ql/-qm/-qh/-qk quality you chose (long side stays the same)
    """
    try:
        config.disable_caching = True      # hashing every Text mobject on every play() is slow and useless here
        config.progress_bar = "none"
    except Exception:
        pass
    if RENDER_MODE == "fast":
        global _PREVIEW_REQUESTED
        try:
            config.transparent = True
            # Unique name for the intermediate transparent movie: a locked leftover from an earlier run
            # (e.g. still open in a player) can then never cause "PermissionError" when Manim writes it.
            if not getattr(config, "output_file", ""):
                config.output_file = f"_text_layer_{os.getpid()}"
            # -p would open the intermediate transparent .mov, which does not play. Remember the request,
            # switch Manim's preview off, and open the finished .mp4 ourselves (QuoteScene.render).
            _PREVIEW_REQUESTED = bool(getattr(config, "preview", False))
            if _PREVIEW_REQUESTED:
                config.preview = False
        except Exception as e:
            logging.warning(f"Could not enable transparent render ({e}); falling back to manim mode.")
    if os.environ.get("VIDEO_FORMAT", "vertical").strip().lower() != "vertical":
        return False
    long_side = max(int(config.pixel_width), int(config.pixel_height))
    short_side = int(round(long_side * 9 / 16 / 2.0)) * 2
    config.pixel_width = short_side
    config.pixel_height = long_side
    config.frame_width = 9.0
    config.frame_height = 16.0
    return True


def fast_mode() -> bool:
    """True when the text-only transparent render + ffmpeg composite path is active."""
    try:
        return RENDER_MODE == "fast" and bool(config.transparent)
    except Exception:
        return False


def is_vertical() -> bool:
    return config.frame_height > config.frame_width


# ----------------------------------------------------------------------------
# 2. Voice: edge-tts -> VoiceRSS fallback -> silence
# ----------------------------------------------------------------------------
def _run_coro(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as ex:  # called from inside a running loop (e.g. Jupyter)
        return ex.submit(asyncio.run, coro).result()


async def _edge_synthesize(text: str, out_path: str, voice: str, rate: str, pitch: str, timeout: float):
    import edge_tts

    kwargs = dict(rate=rate, pitch=pitch)
    try:
        comm = edge_tts.Communicate(text, voice, boundary="WordBoundary", **kwargs)
    except TypeError:  # older edge-tts versions have no boundary argument
        comm = edge_tts.Communicate(text, voice, **kwargs)

    audio = bytearray()
    words: List[WordTiming] = []

    async def _consume():
        async for chunk in comm.stream():
            kind = chunk.get("type")
            if kind == "audio":
                audio.extend(chunk["data"])
            elif kind == "WordBoundary":
                start = chunk["offset"] / 1e7          # 100 ns ticks -> seconds
                end = (chunk["offset"] + chunk["duration"]) / 1e7
                words.append((chunk["text"], start, end))

    await asyncio.wait_for(_consume(), timeout=timeout)
    if len(audio) < 1000:
        raise RuntimeError("edge-tts returned almost no audio")
    with open(out_path, "wb") as f:
        f.write(audio)
    return words


def synthesize_edge(text: str, out_path: str, retries: int = 3, timeout: float = 45.0):
    """Returns (path, word_timings) or (None, []) if edge-tts is unavailable."""
    if not EDGE_ENABLED:
        logging.info("edge-tts disabled via EDGE_TTS_ENABLED=0")
        return None, []
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        logging.warning("edge-tts is not installed (pip install edge-tts); using fallback voice.")
        return None, []

    import time as _time
    for attempt in range(1, retries + 1):
        try:
            logging.info(f"edge-tts ({EDGE_VOICE}) attempt {attempt}/{retries}...")
            words = _run_coro(_edge_synthesize(text, out_path, EDGE_VOICE, EDGE_RATE, EDGE_PITCH, timeout))
            logging.info(f"edge-tts OK: {out_path} ({len(words)} word timings)")
            return out_path, words
        except Exception as e:
            logging.warning(f"edge-tts attempt {attempt}/{retries} failed: {e}")
            if os.path.exists(out_path):
                try:
                    os.remove(out_path)
                except OSError:
                    pass
            if attempt < retries:
                _time.sleep(2.0 * attempt)
    return None, []


def _audio_seconds(path: str) -> float:
    try:
        return len(AudioSegment.from_file(path)) / 1000.0
    except Exception as e:
        logging.warning(f"Could not measure {path}: {e}")
        return 0.0


def display_words(text: str) -> List[str]:
    return [w for w in re.split(r"\s+", text.strip()) if w]


def estimate_word_timings(words: Sequence[str], voice_seconds: float, lead_silence: float = 0.08) -> List[WordTiming]:
    """Spread words over the voice length by character count, with a small pause after punctuation."""
    if not words or voice_seconds <= 0:
        return []
    weights = []
    for w in words:
        wt = max(2.0, len(re.sub(r"\W", "", w)) + 1.0)
        if re.search(r"[,;:]$", w):
            wt += 2.0
        elif re.search(r"[.!?…]$|[.!?][\"'”’)]$", w):
            wt += 3.5
        weights.append(wt)
    usable = max(0.1, voice_seconds - lead_silence)
    total = sum(weights)
    t, out = lead_silence, []
    for w, wt in zip(words, weights):
        span = usable * wt / total
        out.append((w, t, t + span))
        t += span
    return out


def get_voice(
    quote: str,
    fallback_fn: Optional[Callable[[], Optional[str]]] = None,
    out_path: str = "voiceover.mp3",
):
    """
    quote       : plain text to speak (no wrapping quote marks needed)
    fallback_fn : zero-argument callable that returns the path of the ORIGINAL voice
                  (your existing VoiceRSS function, which itself falls back to silence)
    returns     : (audio_path, [(word, start, end), ...], engine_name)
    The word list always matches the words shown on screen, so the text can follow the voice.
    """
    shown = display_words(quote)
    path, edge_words = synthesize_edge(quote, out_path)
    if path and os.path.exists(path):
        dur = _audio_seconds(path)
        if dur > 0:
            if len(edge_words) == len(shown):
                timings = [(s, a, b) for s, (_, a, b) in zip(shown, edge_words)]
            else:
                if edge_words:
                    logging.info("edge-tts word count differs from displayed words; using estimated timings.")
                timings = estimate_word_timings(shown, dur)
            return path, timings, "edge-tts"
        logging.warning("edge-tts file is unreadable; using fallback voice.")

    logging.info("Using fallback voice (VoiceRSS / silent).")
    fb_path = fallback_fn() if fallback_fn else None
    if fb_path and os.path.exists(fb_path):
        dur = _audio_seconds(fb_path)
        return fb_path, estimate_word_timings(shown, dur), "voicerss"
    return None, [], "none"


# ----------------------------------------------------------------------------
# 2b. Background music: random pick from the "music" folder
# ----------------------------------------------------------------------------
def _ffmpeg_for_probe() -> str:
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg") or "ffmpeg"


def _music_playable(path: str) -> bool:
    """Cheap check: big enough to be audio and ffmpeg can decode its first second."""
    try:
        if os.path.getsize(path) < 4096:      # empty files / Git LFS pointers are far smaller
            return False
        r = subprocess.run([_ffmpeg_for_probe(), "-v", "error", "-nostdin", "-t", "1", "-i", path, "-f", "null", "-"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
        return r.returncode == 0
    except Exception:
        return False


def pick_music(work_dir: Optional[str] = None) -> Optional[str]:
    """
    Random track from MUSIC_DIR (the "music" folder next to the scripts). Skips unreadable files and avoids
    repeating the track used by the previous video when there is a choice. Returns None if nothing usable.
    """
    if not os.path.isdir(MUSIC_DIR):
        logging.info(f"No music folder at {MUSIC_DIR}; using the script's default sound (if any).")
        return None
    tracks = []
    for root, _dirs, files in os.walk(MUSIC_DIR):
        for f in files:
            if f.lower().endswith(MUSIC_EXTS):
                tracks.append(os.path.join(root, f))
    if not tracks:
        logging.warning(f"Music folder {MUSIC_DIR} has no audio files ({', '.join(MUSIC_EXTS)}).")
        return None

    state_file = os.path.join(work_dir or os.path.dirname(os.path.abspath(__file__)), ".last_music.txt")
    last = None
    try:
        with open(state_file, "r", encoding="utf-8") as fh:
            last = fh.read().strip()
    except OSError:
        pass

    random.shuffle(tracks)
    if len(tracks) > 1 and last:
        tracks.sort(key=lambda p: os.path.basename(p) == last)   # previous track goes to the back

    for p in tracks:
        if _music_playable(p):
            try:
                with open(state_file, "w", encoding="utf-8") as fh:
                    fh.write(os.path.basename(p))
            except OSError:
                pass
            logging.info(f"Background music: {os.path.basename(p)} (1 of {len(tracks)} in {MUSIC_DIR})")
            return p
        logging.warning(f"Skipping unreadable music file: {p}")
    logging.warning("No playable music file found in the music folder.")
    return None


# ----------------------------------------------------------------------------
# 3. Audio mix: voice + music bed (ducked, faded), normalised
# ----------------------------------------------------------------------------
def build_audio_mix(voice_path: Optional[str], bed_path: Optional[str], total: float,
                    voice_start: float, out_path: str) -> Optional[str]:
    try:
        total_ms = int(total * 1000)
        mix = AudioSegment.silent(duration=total_ms, frame_rate=44100).set_channels(2)

        voice = None
        if voice_path and os.path.exists(voice_path):
            voice = AudioSegment.from_file(voice_path).set_frame_rate(44100).set_channels(2)
            voice = compress_dynamic_range(voice, threshold=-24.0, ratio=4.0, attack=5.0, release=60.0)
            voice = normalize(voice, headroom=1.0)
            if voice_start * 1000 + len(voice) > total_ms:
                voice = voice[: max(0, total_ms - int(voice_start * 1000))]

        bed_ok = bool(bed_path and os.path.exists(bed_path) and os.path.getsize(bed_path) > 1024)
        if bed_path and os.path.exists(bed_path) and not bed_ok:
            logging.warning(f"Music bed {bed_path} is empty/corrupt ({os.path.getsize(bed_path)} bytes) - "
                            "re-copy it (check Git LFS / .gitignore). Continuing with voice only.")
        if bed_ok:
            try:
                bed = AudioSegment.from_file(bed_path).set_frame_rate(44100).set_channels(2)
                if len(bed) > 0:
                    bed = normalize(bed, headroom=0.1)            # same starting loudness for every track
                    if len(bed) > total_ms + 2000:                # long track: start somewhere different each time
                        start = random.randint(0, len(bed) - total_ms)
                        bed = bed[start:start + total_ms]
                    bed = (bed * (total_ms // len(bed) + 1))[:total_ms] + BED_DB
                    if voice is not None:
                        a = int(voice_start * 1000)
                        b = min(total_ms, a + len(voice))
                        bed = (bed[:a] + (bed[a:b] + BED_DUCK_DB).fade_in(200).fade_out(300) + bed[b:])
                    bed = bed.fade_in(800).fade_out(int(FADE_OUT * 1000) + 600)
                    mix = mix.overlay(bed)
            except Exception as e:  # a bad bed must never throw away the voice
                logging.warning(f"Music bed could not be decoded ({e}); continuing with voice only.")

        if voice is not None:
            mix = mix.overlay(voice, position=int(voice_start * 1000))

        mix = mix.fade_out(int(FADE_OUT * 1000))
        mix.export(out_path, format="mp3", bitrate="192k")
        return out_path
    except Exception as e:
        logging.warning(f"Audio mix failed ({e}); caller should add the raw voice instead.")
        return None


# ----------------------------------------------------------------------------
# 4. Visual helpers
# ----------------------------------------------------------------------------
def _text(s: str, size: int, color=WHITE, weight=BOLD, outline: float = 7.0) -> Text:
    kw = dict(font_size=size, weight=weight)
    if QUOTE_FONT:
        kw["font"] = QUOTE_FONT
    t = Text(s, **kw)
    t.set_color(color)
    t.set_stroke(BLACK, width=outline, opacity=0.85, background=True)  # outline = readable on any background
    return t


def cover_fit(mob):
    """Scale an image so it fills the whole frame (crops instead of letterboxing)."""
    fw, fh = config.frame_width, config.frame_height
    if mob.width / mob.height > fw / fh:
        mob.scale_to_fit_height(fh)
    else:
        mob.scale_to_fit_width(fw)
    mob.move_to([0, 0, 0])
    return mob


def make_background_updater(scene, frames: Sequence[str], total: float):
    """Ping-pong playback of the frames (no visible jump when the clip loops) + slow zoom."""
    from manim import ImageMobject  # noqa: F401  (kept for clarity)

    n = len(frames)
    state = {"idx": -1, "base": None}

    def updater(mob, dt):
        if state["base"] is None:
            state["base"] = (mob.width, mob.height)
        t = scene.time
        if n > 1:
            period = 2 * (n - 1)
            i = int(t * SWAP_FPS) % period
            idx = i if i < n else period - i
            if idx != state["idx"]:
                state["idx"] = idx
                mob.pixel_array = np.array(Image.open(frames[idx]).convert("RGBA"))
        zoom = 1.0 + ZOOM_AMOUNT * min(1.0, t / max(total, 0.1))
        bw, _ = state["base"]
        mob.scale_to_fit_width(bw * zoom)
        mob.move_to([0, 0, 0])

    return updater


def make_static_zoom_updater(scene, total: float):
    state = {"base": None}

    def updater(mob, dt):
        if state["base"] is None:
            state["base"] = mob.width
        zoom = 1.0 + ZOOM_AMOUNT * min(1.0, scene.time / max(total, 0.1))
        mob.scale_to_fit_width(state["base"] * zoom)
        mob.move_to([0, 0, 0])

    return updater


def layout_words(words: Sequence[str], font_size: int, max_width: float, line_gap: float = 0.3,
                 word_gap: float = 0.28) -> Tuple[VGroup, List[Text]]:
    """Word-wrap by measured width with a shared baseline per line.
    Returns (VGroup of all words, flat list of word mobjects in reading order)."""
    x_h = _text("x", font_size).height
    desc = max(0.0, _text("xp", font_size).height - x_h)          # descender depth
    pitch = _text("Ag", font_size).height * 1.0 + line_gap          # distance between baselines
    mobs = [_text(w, font_size) for w in words]
    for m in mobs:                                                   # put every word's baseline at y = 0
        has_desc = bool(re.search(r"[gjpqy,;()]", m.text if hasattr(m, "text") else ""))
        m.move_to([0, 0, 0])
        m.shift(DOWN * (m.get_bottom()[1] + (desc if has_desc else 0.0)))

    lines: List[List[Text]] = [[]]
    widths = [0.0]
    for m in mobs:
        add = m.width + (word_gap if lines[-1] else 0.0)
        if lines[-1] and widths[-1] + add > max_width:
            lines.append([])
            widths.append(0.0)
            add = m.width
        lines[-1].append(m)
        widths[-1] += add

    for i, (ln, wdt) in enumerate(zip(lines, widths)):
        x = -wdt / 2
        for m in ln:
            m.move_to([x + m.width / 2, -i * pitch + (m.get_center()[1]), 0])
            x += m.width + word_gap
    block = VGroup(*mobs)
    block.move_to([0, 0, 0])
    return block, mobs


# ----------------------------------------------------------------------------
# 5. The whole timeline
# ----------------------------------------------------------------------------
def plan_timeline(voice_seconds: float) -> dict:
    voice_seconds = max(0.0, voice_seconds)
    voice_start = LEAD_IN
    voice_end = voice_start + voice_seconds
    author_t = voice_end + AUTHOR_GAP
    cta_t = author_t + AUTHOR_HOLD
    total = max(MIN_SECONDS, cta_t + CTA_HOLD + FADE_OUT)
    total = min(total, MAX_SECONDS)
    return dict(voice_start=voice_start, voice_end=voice_end, author_t=author_t, cta_t=cta_t, total=total)


def _wait_until(scene, t: float):
    gap = t - scene.time
    if gap > 1.0 / max(config.frame_rate, 1):
        scene.wait(gap)


# ---- fast path: ffmpeg does background / dim / zoom / fades / audio / encode -----------------------------
def _ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg") or "ffmpeg"


def _find_text_layer(scene) -> Optional[str]:
    """Locate the transparent movie Manim just wrote (works across Manim versions)."""
    fw = getattr(getattr(scene, "renderer", None), "file_writer", None)
    cands = []
    for attr in ("final_file_path", "movie_file_path", "output_file_path"):
        p = getattr(fw, attr, None)
        if p:
            cands.append(str(p))
    plan = getattr(fw, "output_plan", None)
    prim = getattr(plan, "primary_artifact", None)
    for attr in ("path", "file_path"):
        p = getattr(prim, attr, None)
        if p:
            cands.append(str(p))
    for p in cands:
        if os.path.exists(p):
            return p
    names = {type(scene).__name__}
    if getattr(config, "output_file", ""):
        names.add(str(config.output_file))
    best, best_t = None, 0.0
    for root, _dirs, files in os.walk(str(config.media_dir)):
        if "partial_movie_files" in root:
            continue
        for f in files:
            stem, ext = os.path.splitext(f)
            if stem in names and ext.lower() in (".mov", ".webm", ".mp4"):
                p = os.path.join(root, f)
                if os.path.getmtime(p) > best_t:
                    best, best_t = p, os.path.getmtime(p)
    return best


def composite_video(job: dict, text_layer: str, out_path: str) -> None:
    W, H, fps, total = job["w"], job["h"], job["fps"], job["total"]
    zoom = f"(1+{ZOOM_AMOUNT}*min(t,{total:.3f})/{total:.3f})"
    fit = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    push = (f"scale=w='trunc({W}*{zoom}/2)*2':h='trunc({H}*{zoom}/2)*2':eval=frame,crop={W}:{H}")
    dim = f"drawbox=x=0:y=0:w=iw:h=ih:color=black@{DIM_OPACITY}:t=fill"

    cmd = [_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-nostdin"]
    if job.get("bg_video"):
        cmd += ["-stream_loop", "-1", "-i", job["bg_video"]]
        pre = f"setpts=PTS/{BG_SPEED},fps={fps},"
    elif job.get("bg_image"):
        cmd += ["-loop", "1", "-framerate", str(fps), "-i", job["bg_image"]]
        pre = f"fps={fps},"
    else:
        cmd += ["-f", "lavfi", "-i", f"color=c=0x1b1f3b:s={W}x{H}:r={fps}"]
        pre = ""
    cmd += ["-i", text_layer]
    audio = job.get("audio")
    if audio:
        cmd += ["-i", audio]

    graph = (
        f"[0:v]{pre}{fit},{push},{dim}[bg];"
        f"[1:v]format=rgba[fg];"
        f"[bg][fg]overlay=x=0:y=0:format=auto:shortest=1,format=yuv420p,"
        f"fade=t=in:st=0:d={LEAD_IN},fade=t=out:st={max(0.0, total - FADE_OUT):.3f}:d={FADE_OUT}[v]"
    )
    cmd += ["-filter_complex", graph, "-map", "[v]"]
    if audio:
        cmd += ["-map", "2:a", "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-t", f"{total:.3f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", str(CRF), "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
    logging.info("ffmpeg composite: " + " ".join(cmd[:6]) + " ...")
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg composite failed:\n{r.stderr[-1500:]}")


def _open_media(path: str) -> None:
    """Open a finished video in the default player (what -p would do)."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        logging.info(f"Opened preview: {path}")
    except Exception as e:
        logging.warning(f"Could not open preview ({e}); open it manually: {path}")


class QuoteScene(Scene):
    """Base class for the quote scenes. In fast mode it runs the ffmpeg composite after Manim finishes."""

    _qe_job = None

    def render(self, preview: bool = False):
        fast = fast_mode()
        want_preview = bool(preview or _PREVIEW_REQUESTED or getattr(config, "preview", False))
        old_cfg_preview = getattr(config, "preview", False)
        if fast and want_preview:
            # Manim would open the intermediate transparent .mov (it does not play in normal players)
            # and we delete it afterwards. Suppress that; the finished .mp4 is opened below instead.
            try:
                config.preview = False
            except Exception:
                pass
            preview = False
        try:
            result = super().render(preview)
        finally:
            try:
                config.preview = old_cfg_preview
            except Exception:
                pass

        job = self._qe_job
        if job:
            layer = _find_text_layer(self)
            if not layer:
                raise RuntimeError("Could not find the transparent text layer written by Manim.")
            out = os.path.join(os.path.dirname(layer), type(self).__name__ + ".mp4")
            tmp = os.path.join(os.path.dirname(layer), "_composite_tmp.mp4")
            composite_video(job, layer, tmp)
            if not os.path.exists(tmp) or os.path.getsize(tmp) < 10_000:
                raise RuntimeError(f"Composite output looks invalid: {tmp}")
            try:
                if os.path.exists(out):
                    os.remove(out)
                os.replace(tmp, out)
            except OSError as e:   # e.g. the previous mp4 is still open in a player on Windows
                import time as _t
                alt = os.path.join(os.path.dirname(layer), f"{type(self).__name__}_{int(_t.time())}.mp4")
                logging.warning(f"Could not overwrite {out} ({e}); saving as {alt}")
                os.replace(tmp, alt)
                out = alt
            if os.path.abspath(layer) != os.path.abspath(out):
                try:
                    os.remove(layer)
                except OSError:
                    pass
            logging.info(f"Final video: {out}")
            if fast and want_preview:
                _open_media(out)
        elif fast and want_preview:
            layer = _find_text_layer(self)
            if layer:
                _open_media(layer)
        return result


def run_quote(
    scene,
    quote: str,
    author: str,
    voice_path: Optional[str] = None,
    word_timings: Optional[List[WordTiming]] = None,
    bed_path: Optional[str] = None,
    bg_frames: Optional[Sequence[str]] = None,
    bg_image_path: Optional[str] = None,
    bg_video: Optional[str] = None,
    cta: Optional[str] = None,
    work_dir: Optional[str] = None,
    mixed_name: str = "mixed_audio.mp3",
):
    """
    Builds and plays the entire enhanced quote video on `scene`.
    Use ONE of bg_frames (list of image paths = video) or bg_image_path (a still image); with neither,
    a dark gradient-free colour is used.
    """
    from manim import ImageMobject

    cta = CTA_TEXT if cta is None else cta
    music = pick_music(work_dir)
    if music:
        bed_path = music          # the "music" folder wins; the script's own sound is only the fallback
    fw, fh = config.frame_width, config.frame_height
    vertical = fh > fw

    voice_seconds = _audio_seconds(voice_path) if voice_path else 0.0
    tl = plan_timeline(voice_seconds)
    total = tl["total"]
    logging.info(f"Timeline: voice {voice_seconds:.2f}s, total {total:.2f}s, format "
                 f"{config.pixel_width}x{config.pixel_height}")

    # ---- audio: ONE pre-mixed track (bed + ducked voice + fades)
    work_dir = work_dir or os.getcwd()
    mixed = build_audio_mix(voice_path, bed_path, total, tl["voice_start"], os.path.join(work_dir, mixed_name))
    use_fast = fast_mode() and isinstance(scene, QuoteScene)
    if use_fast:
        # raw voice is used by ffmpeg directly if the mix failed
        audio_for_job = mixed or (voice_path if voice_path and os.path.exists(voice_path) else None)
    elif mixed:
        scene.add_sound(mixed)
    elif voice_path and os.path.exists(voice_path):
        scene.add_sound(voice_path, time_offset=tl["voice_start"], gain=+10)

    # ---- background (manim mode only; fast mode leaves it to ffmpeg)
    bg_mob = None
    if use_fast:
        pass                      # ffmpeg draws the background; Manim renders text only
    elif bg_frames:
        bg_mob = cover_fit(ImageMobject(bg_frames[0]))
        bg_mob.set_z_index(-10)
        scene.add(bg_mob)
        bg_mob.add_updater(make_background_updater(scene, list(bg_frames), total))
    elif bg_image_path and os.path.exists(bg_image_path):
        bg_mob = cover_fit(ImageMobject(bg_image_path))
        bg_mob.set_z_index(-10)
        scene.add(bg_mob)
        bg_mob.add_updater(make_static_zoom_updater(scene, total))
    else:
        base = Rectangle(width=fw, height=fh, stroke_width=0, fill_opacity=1, fill_color="#1b1f3b")
        base.set_z_index(-10)
        scene.add(base)

    fade_cover = None
    if not use_fast:
        dim = Rectangle(width=fw + 0.4, height=fh + 0.4, stroke_width=0, fill_color=BLACK, fill_opacity=DIM_OPACITY)
        dim.set_z_index(-5)
        scene.add(dim)
        fade_cover = Rectangle(width=fw + 0.4, height=fh + 0.4, stroke_width=0, fill_color=BLACK, fill_opacity=1)
        fade_cover.set_z_index(100)
        scene.add(fade_cover)

    # ---- text (kept inside the middle safe zone: platform buttons/captions cover the edges)
    words = display_words(quote)
    font_size = 54 if vertical else 44
    max_w = fw * (0.82 if vertical else 0.7)
    block, word_mobs = layout_words(words, font_size, max_w)
    max_h = fh * (0.46 if vertical else 0.5)
    if block.height > max_h:
        block.scale(max_h / block.height)

    author_mob = _text(f"— {author}" if author else "", 34 if vertical else 30, color=YELLOW, outline=6.0)
    author_mob.next_to(block, DOWN, buff=0.55)
    group = VGroup(block, author_mob)
    group.move_to([0, fh * 0.04, 0])
    block_center = block.get_center()

    cta_mob = None
    if cta:
        cta_mob = _text(cta, 34 if vertical else 30, color=WHITE, outline=6.0)
        cta_mob.move_to([0, -fh * 0.30 if vertical else -fh * 0.38, 0])
        if cta_mob.width > fw * 0.86:
            cta_mob.scale(fw * 0.86 / cta_mob.width)

    # ---- timeline
    if use_fast:
        scene._qe_job = dict(
            w=int(config.pixel_width), h=int(config.pixel_height), fps=OUT_FPS, total=total,
            bg_video=bg_video if (bg_video and os.path.exists(bg_video)) else None,
            bg_image=bg_image_path if (bg_image_path and os.path.exists(bg_image_path)) else None,
            audio=audio_for_job,
        )
        if not (scene._qe_job["bg_video"] or scene._qe_job["bg_image"]) and bg_frames:
            # only frames were supplied: let ffmpeg read them as an image sequence is not supported; use first frame
            scene._qe_job["bg_image"] = bg_frames[0]
        scene.wait(LEAD_IN)       # static frame (no updaters) -> not rendered frame by frame
    else:
        scene.play(fade_cover.animate.set_opacity(0), run_time=LEAD_IN, rate_func=lambda t: t)

    timings = word_timings or estimate_word_timings(words, max(voice_seconds, 2.5))
    if len(timings) != len(word_mobs):
        timings = estimate_word_timings(words, max(voice_seconds, 2.5))

    for mob, (_, start, _end) in zip(word_mobs, timings):
        _wait_until(scene, tl["voice_start"] + start)
        scene.play(FadeIn(mob, shift=UP * 0.18, scale=0.92), run_time=0.16)

    _wait_until(scene, tl["author_t"])
    if author:
        scene.play(FadeIn(author_mob, shift=UP * 0.2), run_time=0.5)

    _wait_until(scene, tl["cta_t"])
    if cta_mob is not None:
        scene.play(FadeIn(cta_mob, shift=UP * 0.2), run_time=0.5)

    if use_fast:
        _wait_until(scene, total)      # fade-out is done by ffmpeg
    else:
        _wait_until(scene, total - FADE_OUT)
        scene.play(fade_cover.animate.set_opacity(1), run_time=FADE_OUT, rate_func=lambda t: t)
    return tl
