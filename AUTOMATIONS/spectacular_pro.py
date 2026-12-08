from manim import *
from manim import config 
import requests
import logging
import random
import os
from io import BytesIO
from PIL import Image
import textwrap
from pydub import AudioSegment
import imageio_ffmpeg

# ==========================================
# FOLDER PATH CONFIGURATIONS
# ==========================================
# Default base directory for the original media output
DEFAULT_BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Target directory for the new enhancement media output
ENHANCEMENT_DIR = r"C:\Users\Jeremy\Desktop\StellarViewsDaily"
os.makedirs(ENHANCEMENT_DIR, exist_ok=True)

# Set up logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Resolve default paths relative to the script location
BASE_DIR = DEFAULT_BASE_DIR

# Load API keys from environment variables and safely strip hidden whitespace characters
cat_api_key = os.environ.get("CAT_API_KEY", "").strip() or None
voice_api_key = os.environ.get("VOICE_RSS_API_KEY", "").strip() or None

# Define effect sound file (ensure this file exists)
cool_effect_file = os.path.join(BASE_DIR, "subclip.ogg")
VOICEOVER_FILE = os.path.join(BASE_DIR, "voiceover.mp3")
CAT_IMAGE_FILE = os.path.join(BASE_DIR, "cat_image.jpg")
LOOPED_EFFECT_FILE = os.path.join(BASE_DIR, "looped_effect.mp3")
TRIMMED_EFFECT_FILE = os.path.join(BASE_DIR, "trimmed_voiceover.mp3")
SILENT_FALLBACK_FILE = os.path.join(BASE_DIR, "silent_fallback.mp3")

# ==========================================
# ROBUST WINDOWS FFmpeg & FFPROBE CONFIGURATION
# ==========================================
try:
    # Extract the exact binary path provided by imageio_ffmpeg
    FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
    FFMPEG_DIR = os.path.dirname(FFMPEG_EXE)
    
    # Push this directory to the front of the local execution PATH environment 
    # This ensures Windows 'where' commands and pydub sub-processes catch both ffmpeg and ffprobe
    os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")
    os.environ["IMAGEIO_FFMPEG_EXE"] = FFMPEG_EXE
    
    # Explicitly wire paths directly into pydub configurations
    AudioSegment.converter = FFMPEG_EXE
    
    # Map out the corresponding ffprobe executable name depending on platform
    ffprobe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    FFPROBE_EXE = os.path.join(FFMPEG_DIR, ffprobe_name)
    
    if os.path.exists(FFPROBE_EXE):
        AudioSegment.ffprobe = FFPROBE_EXE
        logging.info(f"Successfully pinned FFmpeg & FFprobe via imageio: {FFMPEG_DIR}")
    else:
        logging.warning("FFmpeg binary found, but ffprobe was missing in imageio binaries directory.")
        
except Exception as e:
    logging.warning(f"Failed to dynamically configure FFmpeg path variables: {e}")

def _create_silent_audio(duration_seconds, out_path=SILENT_FALLBACK_FILE):
    """Create a silent mp3 file for fallback use."""
    duration_seconds = max(0.5, float(duration_seconds))
    ms = int(duration_seconds * 1000)
    silent = AudioSegment.silent(duration=ms)
    silent.export(out_path, format="mp3")
    return out_path

# =========================================================================
# QUOTES THAT CAN NEVER COME BACK EMPTY
# =========================================================================
# ZenQuotes answers a rate limit with HTTP 200 and a fake "quote" ("Too many requests. Obtain an auth key ...",
# author "zenquotes.io"), and an outage / empty list used to end as the literal text "No quote found".
# Every API answer is now validated; the order is  ZenQuotes -> DummyJSON -> a local pool of well-attributed quotes.
# The local pool avoids repeating a quote that was already used recently (shared by the three scripts via a small
# file in the temp folder, so two videos rendered on the same day do not get the same fallback quote).
import re as _qre
import json as _qjson
import time as _qtime
import tempfile as _qtmp
import random as _qrandom
import os as _qos

FALLBACK_QUOTES = [
    {"quote": "The only way to do great work is to love what you do.", "author": "Steve Jobs"},
    {"quote": "Make it work, make it right, make it fast.", "author": "Kent Beck"},
    {"quote": "Simplicity is the soul of efficiency.", "author": "Austin Freeman"},
    {"quote": "Before software can be reusable it first has to be usable.", "author": "Ralph Johnson"},
    {"quote": "Code is like humor. When you have to explain it, it’s bad.", "author": "Cory House"},
    {"quote": "Premature optimization is the root of all evil.", "author": "Donald Knuth"},
    {"quote": "Talk is cheap. Show me the code.", "author": "Linus Torvalds"},
    {"quote": "Programs must be written for people to read, and only incidentally for machines to execute.", "author": "Harold Abelson"},
    {"quote": "Any fool can write code that a computer can understand. Good programmers write code that humans can understand.", "author": "Martin Fowler"},
    {"quote": "Debugging is twice as hard as writing the code in the first place.", "author": "Brian Kernighan"},
    {"quote": "Simplicity is prerequisite for reliability.", "author": "Edsger W. Dijkstra"},
    {"quote": "The function of good software is to make the complex appear to be simple.", "author": "Grady Booch"},
    {"quote": "First, solve the problem. Then, write the code.", "author": "John Johnson"},
    {"quote": "The best way to predict the future is to invent it.", "author": "Alan Kay"},
    {"quote": "Well done is better than well said.", "author": "Benjamin Franklin"},
    {"quote": "Energy and persistence conquer all things.", "author": "Benjamin Franklin"},
    {"quote": "Imagination is more important than knowledge.", "author": "Albert Einstein"},
    {"quote": "The important thing is not to stop questioning.", "author": "Albert Einstein"},
    {"quote": "The unexamined life is not worth living.", "author": "Socrates"},
    {"quote": "The only thing we have to fear is fear itself.", "author": "Franklin D. Roosevelt"},
    {"quote": "Genius is one percent inspiration and ninety-nine percent perspiration.", "author": "Thomas Edison"},
    {"quote": "Stay hungry, stay foolish.", "author": "Steve Jobs"},
    {"quote": "If I have seen further, it is by standing on the shoulders of giants.", "author": "Isaac Newton"},
    {"quote": "A journey of a thousand miles begins with a single step.", "author": "Lao Tzu"},
    {"quote": "He who has a why to live can bear almost any how.", "author": "Friedrich Nietzsche"},
    {"quote": "Not all those who wander are lost.", "author": "J.R.R. Tolkien"},
    {"quote": "Little by little, one travels far.", "author": "J.R.R. Tolkien"},
    {"quote": "The cosmos is within us. We are made of star-stuff.", "author": "Carl Sagan"},
    {"quote": "Look up at the stars and not down at your feet.", "author": "Stephen Hawking"},
    {"quote": "Nothing in life is to be feared, it is only to be understood.", "author": "Marie Curie"},
    {"quote": "Do not wait to strike till the iron is hot; but make it hot by striking.", "author": "William Butler Yeats"},
    {"quote": "I attribute my success to this: I never gave or took any excuse.", "author": "Florence Nightingale"},
    {"quote": "The best time to plant a tree was twenty years ago. The second best time is now.", "author": "Chinese Proverb"},
    {"quote": "Fall seven times, stand up eight.", "author": "Japanese Proverb"},
    {"quote": "Dream big and dare to fail.", "author": "Norman Vaughan"},
    {"quote": "It is not the mountain we conquer, but ourselves.", "author": "Edmund Hillary"},
    {"quote": "What you do every day matters more than what you do once in a while.", "author": "Gretchen Rubin"},
    {"quote": "Do what you can, with what you have, where you are.", "author": "Theodore Roosevelt"},
    {"quote": "Courage is grace under pressure.", "author": "Ernest Hemingway"},
    {"quote": "Perseverance is not a long race; it is many short races one after the other.", "author": "Walter Elliot"},
    {"quote": "Great things are done by a series of small things brought together.", "author": "Vincent van Gogh"},
    {"quote": "The most effective way to do it is to do it.", "author": "Amelia Earhart"},
    {"quote": "You miss one hundred percent of the shots you don’t take.", "author": "Wayne Gretzky"},
    {"quote": "Success is the sum of small efforts, repeated day in and day out.", "author": "Robert Collier"},
    {"quote": "Whether you think you can or you think you can’t, you’re right.", "author": "Henry Ford"},
]

EDUCATION_FALLBACK_QUOTES = [
    {"quote": "Education is the most powerful weapon which you can use to change the world.", "author": "Nelson Mandela"},
    {"quote": "An investment in knowledge pays the best interest.", "author": "Benjamin Franklin"},
    {"quote": "Live as if you were to die tomorrow. Learn as if you were to live forever.", "author": "Mahatma Gandhi"},
    {"quote": "The beautiful thing about learning is that no one can take it away from you.", "author": "B.B. King"},
    {"quote": "The roots of education are bitter, but the fruit is sweet.", "author": "Aristotle"},
    {"quote": "The mind is not a vessel to be filled, but a fire to be kindled.", "author": "Plutarch"},
    {"quote": "Anyone who stops learning is old, whether at twenty or eighty.", "author": "Henry Ford"},
    {"quote": "The more that you read, the more things you will know. The more that you learn, the more places you’ll go.", "author": "Dr. Seuss"},
]

_BAD_QUOTE_RE = _qre.compile(r"too many requests|auth key|no quote found|rate.?limit|zenquotes|api key|unauthori[sz]ed|<[^>]+>|\berror\b", _qre.I)
_QUOTE_USED_FILE = _qos.path.join(_qtmp.gettempdir(), "manim_quote_fallback_used.json")


def _clean_quote_text(text):
    text = _qre.sub(r"\s+", " ", str(text or "")).strip()
    return text.strip("\"'\u201c\u201d\u2018\u2019").strip()


def is_valid_quote(quote, author):
    """True only for a real, usable quote: sensible length, a named author, and not an API error message."""
    q, a = _clean_quote_text(quote), _clean_quote_text(author)
    if not (12 <= len(q) <= 180):
        return False
    if not a or len(a) > 60 or a.lower() in {"unknown", "anonymous", "zenquotes.io", "none", "null"}:
        return False
    return not (_BAD_QUOTE_RE.search(q) or _BAD_QUOTE_RE.search(a))


def pick_fallback_quote(pool=None):
    """A quote from the local pool, avoiding the ones used recently (so the day's videos differ)."""
    pool = pool or FALLBACK_QUOTES
    try:
        with open(_QUOTE_USED_FILE, "r", encoding="utf-8") as fh:
            used = [str(x) for x in _qjson.load(fh)]
    except Exception:
        used = []
    fresh = [item for item in pool if item["quote"] not in used] or pool
    choice = _qrandom.choice(fresh)
    try:
        with open(_QUOTE_USED_FILE, "w", encoding="utf-8") as fh:
            _qjson.dump(([u for u in used if u != choice["quote"]] + [choice["quote"]])[-40:], fh)
    except Exception:
        pass
    return dict(choice)


def get_valid_quote(pool=None, max_attempts=3, timeout=8):
    """ZenQuotes (validated, with back-off) -> DummyJSON -> local pool.  Never returns an empty or error quote."""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
    sources = (
        ("ZenQuotes", "https://zenquotes.io/api/random",
         lambda d: (d[0].get("q"), d[0].get("a")) if isinstance(d, list) and d and isinstance(d[0], dict) else (None, None)),
        ("DummyJSON", "https://dummyjson.com/quotes/random",
         lambda d: (d.get("quote"), d.get("author")) if isinstance(d, dict) else (None, None)),
    )
    for name, url, extract in sources:
        for attempt in range(1, max_attempts + 1):
            try:
                resp = requests.get(url, headers=headers, timeout=timeout)
                resp.raise_for_status()
                q, a = extract(resp.json())
                if is_valid_quote(q, a):
                    result = {"quote": _clean_quote_text(q), "author": _clean_quote_text(a)}
                    logging.info(f"Quote from {name}: {result}")
                    return result
                logging.warning(f"{name} returned an unusable quote (rate-limit notice / empty / no author): {q!r} - {a!r}")
                if name == "ZenQuotes":
                    break          # a rate-limit notice repeats: go to the next source instead of hammering it
            except Exception as exc:
                logging.error(f"{name} quote request failed (attempt {attempt}/{max_attempts}): {exc}")
                if attempt < max_attempts:
                    _qtime.sleep((2 ** (attempt - 1)) + _qrandom.uniform(0, 0.5))
    result = pick_fallback_quote(pool)
    logging.info(f"Using a local fallback quote: {result}")
    return result


def fetch_quote():
    """A validated quote: ZenQuotes, then DummyJSON, then the local pool. Never empty."""
    return get_valid_quote(FALLBACK_QUOTES)


def fetch_education_quote():
    """A quote about education/learning: ZenQuotes' list filtered by keyword (validated), else the education pool."""
    education_keywords = ["education", "learn", "knowledge", "teach", "mind", "wisdom", "study", "growth", "book", "school"]
    try:
        response = requests.get("https://zenquotes.io/api/quotes", timeout=10, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"})
        response.raise_for_status()
        data = response.json()
        if isinstance(data, list):
            matching = [
                {"quote": _clean_quote_text(item.get("q")), "author": _clean_quote_text(item.get("a"))}
                for item in data
                if isinstance(item, dict) and is_valid_quote(item.get("q"), item.get("a"))
                and any(kw in str(item.get("q", "")).lower() for kw in education_keywords)
            ]
            if matching:
                return random.choice(matching)
    except Exception as exc:
        logging.error(f"Error fetching education quote: {exc}")
    return pick_fallback_quote(EDUCATION_FALLBACK_QUOTES)

def fetch_cat_image(api_key, target_width=1280, target_height=720):
    """
    Fetches a random cat image from TheCatAPI and saves it locally.
    """
    if not api_key:
        logging.warning("CAT_API_KEY is missing or invalid. Skipping background image.")
        return None

    url = "https://api.thecatapi.com/v1/images/search"
    headers = {"x-api-key": api_key}
    try:
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        data = response.json()
        if isinstance(data, list) and data:
            if "url" in data[0]:
                image_url = data[0]["url"]
                response = requests.get(image_url, timeout=20)
                response.raise_for_status()
                img = Image.open(BytesIO(response.content))
                img = img.convert("RGB")
                img.save(CAT_IMAGE_FILE)
                return CAT_IMAGE_FILE
            else:
                logging.error("No 'url' key found in the response data.")
        else:
            logging.error("API response is not a valid list or is empty.")
    except requests.exceptions.RequestException as e:
        logging.error(f"Error fetching cat image: {e}")
    except Exception as e:
        logging.error(f"Error processing cat image: {e}")
    return None

def fetch_voiceover_voicerss(quote, api_key):
    """Fetches voiceover for the given quote using VoiceRSS API."""
    if not api_key:
        logging.warning("VOICE_RSS_API_KEY is not set; using silent fallback voiceover.")
        return _create_silent_audio(4, out_path=VOICEOVER_FILE)

    url = "https://api.voicerss.org/"
    params = {
        "key": api_key,
        "hl": "en-us",
        "src": quote,
        "r": "0",
        "c": "mp3",
        "f": "44khz_16bit_stereo",
        "b64": "false",
        "v": "John"
    }
    try:
        response = requests.get(url, params=params, timeout=20)
        response.raise_for_status()

        ct = response.headers.get("Content-Type", "")
        if "audio" not in ct.lower() and not response.content.startswith(b"ID3"):
            logging.error(f"VoiceRSS returned non-audio content ({ct}); using silent fallback. Payload: {response.text[:100]}")
            return _create_silent_audio(4, out_path=VOICEOVER_FILE)

        if len(response.content) < 1000:
            logging.warning("Voiceover payload is suspiciously small; using silent fallback.")
            return _create_silent_audio(4, out_path=VOICEOVER_FILE)

        with open(VOICEOVER_FILE, "wb") as f:
            f.write(response.content)
        return VOICEOVER_FILE
    except requests.exceptions.RequestException as e:
        logging.error(f"Error fetching voiceover: {e}")
    except Exception as e:
        logging.error(f"Error saving voiceover: {e}")

    return _create_silent_audio(4, out_path=VOICEOVER_FILE)

# =========================================================================
# ENHANCEMENTS: edge-tts voice (VoiceRSS stays as fallback), bigger quote font, CTA, random background music
# =========================================================================
import asyncio as _asyncio
import sys
import time as _time
import subprocess as _subprocess
from concurrent.futures import ThreadPoolExecutor as _ThreadPoolExecutor

EDGE_TTS_ENABLED = os.environ.get("EDGE_TTS_ENABLED", "1").strip().lower() not in ("0", "false", "no")
EDGE_TTS_VOICE = os.environ.get("EDGE_TTS_VOICE", "en-US-GuyNeural").strip()   # e.g. en-US-AndrewNeural, en-GB-RyanNeural
EDGE_TTS_RATE = os.environ.get("EDGE_TTS_RATE", "-5%").strip()
EDGE_TTS_PITCH = os.environ.get("EDGE_TTS_PITCH", "+0Hz").strip()

QUOTE_FONT_SIZE = int(os.environ.get("QUOTE_FONT_SIZE", "60"))     # was Manim's default (48) shrunk to fit 40-char lines
QUOTE_WRAP_CHARS = int(os.environ.get("QUOTE_WRAP_CHARS", "26"))   # shorter lines => bigger letters at the same frame width
AUTHOR_FONT_SIZE = int(os.environ.get("AUTHOR_FONT_SIZE", "32"))   # was 24
CTA_TEXT = os.environ.get("QUOTE_CTA", "Follow for daily inspiration").strip()
CTA_FONT_SIZE = int(os.environ.get("CTA_FONT_SIZE", "34"))
CTA_TIME = 0.8     # seconds for the CTA to fade in
CTA_HOLD = 1.2     # seconds the CTA stays on screen after it appears

MUSIC_DIR = os.environ.get("QUOTE_MUSIC_DIR", "").strip() or os.path.join(os.path.dirname(os.path.abspath(__file__)), "music")
MUSIC_EXTS = (".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".opus")

VOICE_GAIN_DB = 20          # gain applied to the voice track (VoiceRSS needed a boost; edge-tts does not)
EDGE_VOICE_GAIN_DB = 0


def _speakable(text):
    return (text or "").strip().strip('"\u201c\u201d').strip()


def _run_coro(coro):
    try:
        _asyncio.get_running_loop()
    except RuntimeError:
        return _asyncio.run(coro)
    with _ThreadPoolExecutor(max_workers=1) as ex:      # inside a running loop (e.g. Jupyter)
        return ex.submit(_asyncio.run, coro).result()


def _edge_tts_to_file(text, out_path, retries=3, timeout=45):
    """Synthesize `text` with edge-tts into out_path (mp3). Returns True on success."""
    if not EDGE_TTS_ENABLED:
        return False
    try:
        import edge_tts
    except ImportError:
        logging.warning("edge-tts is not installed (pip install edge-tts); using the VoiceRSS fallback voice.")
        return False

    async def _go():
        comm = edge_tts.Communicate(text, EDGE_TTS_VOICE, rate=EDGE_TTS_RATE, pitch=EDGE_TTS_PITCH)
        await _asyncio.wait_for(comm.save(out_path), timeout=timeout)

    for attempt in range(1, retries + 1):
        try:
            logging.info(f"edge-tts ({EDGE_TTS_VOICE}) attempt {attempt}/{retries}...")
            _run_coro(_go())
            if os.path.exists(out_path) and os.path.getsize(out_path) > 1000:
                try:   # louder, more even voice: compress the peaks, then raise the peak to -1 dB (no clipping)
                    from pydub.effects import normalize, compress_dynamic_range
                    seg = AudioSegment.from_file(out_path)
                    seg = compress_dynamic_range(seg, threshold=-24.0, ratio=4.0, attack=5.0, release=60.0)
                    normalize(seg, headroom=1.0).export(out_path, format="mp3")
                except Exception as e:
                    logging.warning(f"Could not normalise edge-tts audio ({e}); using it as is.")
                return True
            raise RuntimeError("edge-tts produced an empty file")
        except Exception as e:
            logging.warning(f"edge-tts attempt {attempt}/{retries} failed: {e}")
            try:
                if os.path.exists(out_path):
                    os.remove(out_path)
            except OSError:
                pass
            if attempt < retries:
                _time.sleep(2.0 * attempt)
    return False


def _music_playable(path):
    try:
        if os.path.getsize(path) < 4096:       # empty files / Git LFS pointers are far smaller
            return False
        exe = globals().get("FFMPEG_EXE") or "ffmpeg"
        r = _subprocess.run([exe, "-v", "error", "-nostdin", "-t", "1", "-i", path, "-f", "null", "-"],
                            stdout=_subprocess.DEVNULL, stderr=_subprocess.PIPE, timeout=30)
        return r.returncode == 0
    except Exception:
        return False


def pick_music():
    """Random playable track from the "music" folder next to the scripts, or None (then the old sound is used)."""
    if not os.path.isdir(MUSIC_DIR):
        return None
    tracks = []
    for root, _dirs, files in os.walk(MUSIC_DIR):
        tracks += [os.path.join(root, f) for f in files if f.lower().endswith(MUSIC_EXTS)]
    random.shuffle(tracks)
    for p in tracks:
        if _music_playable(p):
            logging.info(f"Background music: {os.path.basename(p)} (1 of {len(tracks)})")
            return p
        logging.warning(f"Skipping unreadable music file: {p}")
    return None


def create_cta_mobject(frame_width):
    cta = Text(CTA_TEXT, font_size=CTA_FONT_SIZE)
    cta.set_color(WHITE)
    if cta.width > frame_width * 0.9:
        cta.scale(frame_width * 0.9 / cta.width)
    cta.to_edge(DOWN, buff=0.5)
    return cta


# -------------------------------------------------------------------------
# Windows file-lock protection: render to a unique temp name, then copy to the usual file name.
# (Manim cannot overwrite an .mp4 that a player still has open -> "PermissionError: [Errno 13]".)
# -------------------------------------------------------------------------
_PREVIEW_REQUESTED = False
try:
    if not getattr(config, "output_file", ""):
        config.output_file = f"_render_{os.getpid()}"       # unique, never locked by an earlier preview
    _PREVIEW_REQUESTED = bool(getattr(config, "preview", False))
    if _PREVIEW_REQUESTED:
        config.preview = False                              # we open the finished file ourselves below
except Exception as _e:
    logging.warning(f"Could not enable lock-safe output ({_e}); using Manim defaults.")


def _open_media(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            _subprocess.Popen(["open", path])
        else:
            _subprocess.Popen(["xdg-open", path])
    except Exception as e:
        logging.warning(f"Could not open preview ({e}); open it manually: {path}")


def _find_rendered_file(scene):
    fw = getattr(getattr(scene, "renderer", None), "file_writer", None)
    for attr in ("final_file_path", "movie_file_path", "output_file_path"):
        p = getattr(fw, attr, None)
        if p and os.path.exists(str(p)):
            return str(p)
    stem = str(getattr(config, "output_file", "") or "")
    best, best_t = None, 0.0
    for root, _d, files in os.walk(str(config.media_dir)):
        if "partial_movie_files" in root:
            continue
        for f in files:
            if os.path.splitext(f)[0] == stem and f.lower().endswith((".mp4", ".mov", ".webm")):
                p = os.path.join(root, f)
                if os.path.getmtime(p) > best_t:
                    best, best_t = p, os.path.getmtime(p)
    return best


# -------------------------------------------------------------------------
# FAST RENDER MODE (default): Manim draws ONLY the text on a transparent layer; one ffmpeg pass then adds the
# background video/image, the audio mix and the final encode. Same look, far fewer Manim frames to draw.
#   QUOTE_RENDER_MODE=manim  -> old behaviour (everything drawn by Manim, slow)
#   QUOTE_FPS=30             -> render at 30 fps (halves the work; output folder becomes ...p30)
# -------------------------------------------------------------------------
QUOTE_RENDER_MODE = os.environ.get("QUOTE_RENDER_MODE", "fast").strip().lower()
BG_SPEED = float(os.environ.get("QUOTE_BG_SPEED", "0.5"))      # the footage has always played at half speed
QUOTE_CRF = int(os.environ.get("QUOTE_CRF", "20"))
try:
    config.disable_caching = True      # hashing every Text mobject on each play() is slow and useless here
    config.progress_bar = "none"
    if os.environ.get("QUOTE_FPS", "").strip():
        config.frame_rate = int(os.environ["QUOTE_FPS"])
    if QUOTE_RENDER_MODE == "fast":
        config.transparent = True
except Exception as _e:
    logging.warning(f"Could not enable fast render mode ({_e}); using normal Manim rendering.")


def _fast_mode():
    try:
        return QUOTE_RENDER_MODE == "fast" and bool(config.transparent)
    except Exception:
        return False


def _image_covers_frame(path):
    """True if the image, fitted to the frame width (as before), covers the whole frame height."""
    try:
        with Image.open(path) as im:
            w, h = im.size
        return (h / float(w)) >= (config.frame_height / float(config.frame_width)) - 1e-3
    except Exception:
        return False


def _composite_fast(scene, layer, out_path, total):
    """ffmpeg: background (video at half speed / image) + transparent text layer + audio mix -> mp4."""
    W, H, fps = int(config.pixel_width), int(config.pixel_height), int(config.frame_rate)
    exe = globals().get("FFMPEG_EXE") or "ffmpeg"
    cmd = [exe, "-y", "-hide_banner", "-loglevel", "error", "-nostdin"]
    bg_video, bg_image = scene._qe_bg_video, scene._qe_bg_image
    if bg_video:
        cmd += ["-stream_loop", "-1", "-i", bg_video]
        pre = f"setpts=PTS/{BG_SPEED},fps={fps},"
    elif bg_image:
        cmd += ["-loop", "1", "-framerate", str(fps), "-i", bg_image]
        pre = f"fps={fps},"
    else:
        cmd += ["-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={fps}"]
        pre = ""
    cmd += ["-i", layer]
    audio = [(p, off, g) for (p, off, g) in (scene._qe_audio or []) if p and os.path.exists(p)]
    for p, _off, _g in audio:
        cmd += ["-i", p]

    # same fit as before: scale to the frame width, centre-crop if taller, black bars if shorter
    fit = f"scale={W}:-2,pad={W}:'max(ih,{H})':0:'(oh-ih)/2':color=black,crop={W}:{H}"
    graph = (f"[0:v]{pre}{fit}[bg];[1:v]format=rgba[fg];"
             f"[bg][fg]overlay=x=0:y=0:format=auto:shortest=1,format=yuv420p[v]")
    if audio:
        parts, labels = [], ""
        for i, (_p, off, g) in enumerate(audio):
            f = f"[{2 + i}:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={g}dB"
            if off:
                f += f",adelay={int(off * 1000)}|{int(off * 1000)}"
            parts.append(f + f"[a{i}]")
            labels += f"[a{i}]"
        mix = (f"{labels}amix=inputs={len(audio)}:duration=longest:normalize=0," if len(audio) > 1 else f"{labels}anull,")
        graph += ";" + ";".join(parts) + ";" + mix + f"alimiter=limit=0.95,atrim=0:{total:.3f}[a]"
    cmd += ["-filter_complex", graph, "-map", "[v]"]
    if audio:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-t", f"{total:.3f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", str(QUOTE_CRF), "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
    r = _subprocess.run(cmd, stdout=_subprocess.PIPE, stderr=_subprocess.PIPE, text=True)
    if r.returncode != 0 or not os.path.exists(out_path) or os.path.getsize(out_path) < 10_000:
        raise RuntimeError("ffmpeg composite failed (set QUOTE_RENDER_MODE=manim to use the old path):\n" + (r.stderr or "")[-1500:])


class _LockSafeScene(Scene):
    """Fast composite + lock-safe output: the finished video is copied to <SceneName>.mp4 even if an old copy is locked."""

    _qe_audio = None
    _qe_bg_video = None
    _qe_bg_image = None
    _qe_total = None

    def add_sound(self, sound_file, time_offset=0, gain=None, **kwargs):
        if _fast_mode():     # ffmpeg mixes the audio in the final pass
            self._qe_audio = (self._qe_audio or []) + [(sound_file, time_offset or 0, gain or 0)]
            return
        return super().add_sound(sound_file, time_offset, gain, **kwargs)

    def tear_down(self):
        try:
            self._qe_total = float(self.time)
        except Exception:
            pass
        return super().tear_down()

    def render(self, preview=False):
        result = super().render(False)
        temp = _find_rendered_file(self)
        final = temp
        if temp and os.path.basename(temp).startswith("_render_"):
            import shutil as _shutil
            src = temp
            if _fast_mode():
                src = os.path.join(os.path.dirname(temp), "_composite_tmp.mp4")
                _composite_fast(self, temp, src, self._qe_total or 7.0)
            ext = os.path.splitext(src)[1]
            final = os.path.join(os.path.dirname(temp), type(self).__name__ + ext)
            try:
                if os.path.exists(final):
                    os.remove(final)
                _shutil.copyfile(src, final)
            except OSError as e:     # old file still open in a player: keep this render under a new name
                final = os.path.join(os.path.dirname(temp), f"{type(self).__name__}_{int(_time.time())}{ext}")
                logging.warning(f"Could not overwrite the previous video ({e}); saved as {final}")
                _shutil.copyfile(src, final)
            for leftover in (temp, src, os.path.splitext(temp)[0] + ".wav"):   # temp video(s) + Manim's temp audio
                try:
                    if os.path.exists(leftover):
                        os.remove(leftover)
                except OSError:
                    pass
            logging.info(f"Final video: {final}")
        if final and (preview or _PREVIEW_REQUESTED):
            _open_media(final)
        return result


def fetch_voiceover(quote, api_key):
    """edge-tts first; the original VoiceRSS voice (then silence) is the fallback."""
    global VOICE_GAIN_DB
    if _edge_tts_to_file(_speakable(quote), VOICEOVER_FILE):
        VOICE_GAIN_DB = EDGE_VOICE_GAIN_DB
        return VOICEOVER_FILE
    logging.info("edge-tts unavailable; using the VoiceRSS fallback voice.")
    VOICE_GAIN_DB = 20
    return fetch_voiceover_voicerss(quote, api_key)


def create_quote_mobjects(quote_text, quote_author, frame_width, frame_height):
    """Creates properly formatted text objects for the quote and author."""
    wrapped_quote = "\n".join(textwrap.wrap(quote_text, width=QUOTE_WRAP_CHARS))
    quote_mobject = Paragraph(wrapped_quote, alignment="center", line_spacing=0.6, font_size=QUOTE_FONT_SIZE)
    quote_mobject.set_color_by_gradient(WHITE, YELLOW)
    quote_mobject.set_width(min(quote_mobject.width, frame_width * 0.86))
    quote_mobject.set_height(min(quote_mobject.height, frame_height * 0.58))
    author_mobject = Text(f"{quote_author}", font_size=AUTHOR_FONT_SIZE, color=YELLOW)
    return quote_mobject, author_mobject

def get_audio_duration(audio_file):
    """Returns the duration (in seconds) of the given audio file."""
    if not audio_file or not os.path.exists(audio_file):
        return 0.0
    try:
        audio = AudioSegment.from_file(audio_file)
        return len(audio) / 1000.0
    except Exception as e:
        logging.warning(f"Could not measure audio duration for {audio_file}: {e}")
        return 0.0

def loop_sound(audio_file, target_duration):
    """Loops and trims an audio file to match the target duration."""
    if not audio_file or not os.path.exists(audio_file):
        logging.warning(f"Audio file {audio_file} not found. Using silent fallback.")
        return _create_silent_audio(target_duration, out_path=LOOPED_EFFECT_FILE)
    try:
        audio = AudioSegment.from_file(audio_file)
        original_len = len(audio) / 1000.0
        if original_len <= 0:
            logging.warning(f"Original audio has zero length: {audio_file}. Using silent fallback.")
            return _create_silent_audio(target_duration, out_path=LOOPED_EFFECT_FILE)
        full_audio = (audio * (int(target_duration / original_len) + 1))[:int(target_duration * 1000)]
        full_audio.export(LOOPED_EFFECT_FILE, format="mp3")
        return LOOPED_EFFECT_FILE
    except Exception as e:
        logging.warning(f"loop_sound failed for {audio_file}: {e}. Using silent fallback.")
        return _create_silent_audio(target_duration, out_path=LOOPED_EFFECT_FILE)

def trim_audio(audio_file, max_duration=30):
    """
    Trims the given audio file to a maximum duration (in seconds).
    Returns the path to the trimmed audio file.
    """
    if not audio_file or not os.path.exists(audio_file):
        logging.warning(f"trim_audio: input audio file does not exist: {audio_file}")
        return _create_silent_audio(min(max_duration, 4), out_path=TRIMMED_EFFECT_FILE)
    try:
        audio = AudioSegment.from_file(audio_file)
        trimmed_audio = audio[:int(max_duration * 1000)]  # Trim to max_duration seconds
        trimmed_audio.export(TRIMMED_EFFECT_FILE, format="mp3")
        return TRIMMED_EFFECT_FILE
    except Exception as e:
        logging.warning(f"trim_audio failed for {audio_file}: {e}. Using silent fallback.")
        return _create_silent_audio(min(max_duration, 4), out_path=TRIMMED_EFFECT_FILE)

# ---------------------
# Randomized text animation styles
# ---------------------
def _glowify(mobj, layers=3, scale_step=1.04, opacity_step=0.12):
    layers_list = []
    for i in range(layers, 0, -1):
        try:
            copy = mobj.copy()
            copy.set_opacity(max(0.02, opacity_step * i))
            copy.scale(scale_step * (1 + (i * 0.01)))
            layers_list.append(copy)
        except Exception:
            continue
    try:
        layers_list.append(mobj)
        return VGroup(*layers_list)
    except Exception:
        return mobj

def style_handwriting(scene, quote_mobject, author_mobject, sync_duration=None, raw_text=None):
    scene.add(quote_mobject)
    run = min(sync_duration * 0.6, 4.0) if sync_duration else 2.0
    try:
        scene.play(Write(quote_mobject), run_time=run)
    except Exception:
        scene.play(FadeIn(quote_mobject), run_time=min(1.2, run))
    scene.play(FadeIn(author_mobject), run_time=0.8)

def style_wordbyword(scene, q_mobj, a_mobj, sync_duration=None, raw_text=None, **kwargs):
    total_duration = sync_duration or 5.0
    text_source = None
    if raw_text:
        text_source = raw_text.strip().replace("\n", " ")
    else:
        try:
            if hasattr(q_mobj, "get_text"):
                text_source = q_mobj.get_text()
            elif hasattr(q_mobj, "text"):
                text_source = q_mobj.text
        except Exception:
            text_source = None

    if not text_source:
        scene.add(q_mobj)
        scene.play(FadeIn(q_mobj), run_time=min(1.0, total_duration * 0.2))
        scene.play(FadeIn(a_mobj), run_time=0.7)
        return

    words = [w for w in text_source.split(" ") if w.strip()]
    if not words:
        scene.add(q_mobj)
        scene.play(FadeIn(q_mobj), run_time=min(1.0, total_duration * 0.2))
        scene.play(FadeIn(a_mobj), run_time=0.7)
        return

    try:
        preferred_width = getattr(q_mobj, "width", 0) or 0
        max_width = min(preferred_width if preferred_width > 0 else scene.camera.frame_width * 0.8,
                        scene.camera.frame_width * 0.9)
    except Exception:
        max_width = scene.camera.frame_width * 0.9

    base_font = 40
    try:
        base_font = getattr(q_mobj, "font_size", base_font) or base_font
    except Exception:
        pass

    word_mobs = []
    for w in words:
        try:
            wm = Text(w, font_size=base_font)
        except Exception:
            wm = Text(w)
        try:
            if wm.width > max_width:
                scale_factor = (max_width / wm.width) * 0.95
                wm.scale(scale_factor)
        except Exception:
            pass
        word_mobs.append(wm)

    lines = []
    current_line = VGroup()
    spacing = 0.12
    for wm in word_mobs:
        if len(current_line) == 0:
            current_line.add(wm)
            try:
                current_line.arrange(RIGHT, buff=spacing)
            except Exception:
                pass
            continue

        current_line.add(wm)
        try:
            current_line.arrange(RIGHT, buff=spacing)
            if current_line.width > max_width:
                current_line.remove(wm)
                lines.append(current_line)
                current_line = VGroup()
                current_line.add(wm)
                try:
                    current_line.arrange(RIGHT, buff=spacing)
                except Exception:
                    pass
        except Exception:
            pass

    if len(current_line) > 0:
        lines.append(current_line)

    if not lines:
        scene.add(q_mobj)
        scene.play(FadeIn(q_mobj), run_time=min(1.0, total_duration * 0.2))
        scene.play(FadeIn(a_mobj), run_time=0.7)
        return

    for ln in lines:
        try:
            ln.arrange(RIGHT, buff=spacing)
        except Exception:
            pass

    lines_group = VGroup(*lines)
    try:
        lines_group.arrange(DOWN, buff=0.15)
        try:
            target_center = q_mobj.get_center()
        except Exception:
            target_center = ORIGIN
        lines_group.move_to(target_center)
    except Exception:
        lines_group.center()

    scene.add(lines_group)

    ordered_words = []
    for ln in lines:
        for sub in ln:
            ordered_words.append(sub)

    run_words = max(1.0, min(total_duration * 0.55, 6.0))
    lag_ratio = 0.12 if len(ordered_words) < 12 else 0.06

    try:
        scene.play(
            LaggedStart(*[FadeIn(w, shift=UP, scale=0.95) for w in ordered_words], lag_ratio=lag_ratio),
            run_time=run_words,
        )
    except Exception:
        scene.play(FadeIn(lines_group), run_time=min(1.2, run_words))

    try:
        scene.play(FadeIn(a_mobj, shift=UP), run_time=0.7)
    except Exception:
        scene.add(a_mobj)

def style_mask_reveal(scene, quote_mobject, author_mobject, sync_duration=None, raw_text=None):
    try:
        scene.add(quote_mobject)
    except Exception:
        pass

    try:
        left_pt = quote_mobject.get_left()
        right_pt = quote_mobject.get_right()
        top_pt = quote_mobject.get_top()
        bottom_pt = quote_mobject.get_bottom()
        center_pt = quote_mobject.get_center()

        left_x = float(left_pt[0])
        right_x = float(right_pt[0])
        center_y = float(center_pt[1])
        width = max(0.01, right_x - left_x)
        height = max(0.5, float(top_pt[1] - bottom_pt[1]))
    except Exception:
        center_pt = quote_mobject.get_center() if hasattr(quote_mobject, "get_center") else ORIGIN
        center_y = float(center_pt[1]) if hasattr(center_pt, "__len__") else 0.0
        width = scene.camera.frame_width * 0.7
        height = scene.camera.frame_height * 0.35
        left_x = -width / 2 + float(center_pt[0]) if hasattr(center_pt, "__len__") else -width / 2

    n_shards = 8
    try:
        n_shards = max(4, min(12, int(width // (scene.camera.frame_width * 0.06)) or 8))
    except Exception:
        n_shards = 8

    shard_w = width / n_shards * 1.02
    shards = []

    for i in range(n_shards):
        try:
            shard = Rectangle(width=shard_w, height=height * 1.15)
            shard.set_fill(BLACK, opacity=0.95)
            shard.set_stroke(width=0)
            x = left_x + shard_w * (i + 0.5)
            shard.move_to(RIGHT * x + UP * center_y)
            try:
                shard.set_z_index(1000)
            except Exception:
                pass
            scene.add(shard)
            shards.append(shard)
        except Exception:
            continue

    total_shard_time = min(sync_duration * 0.35, 1.2) if sync_duration else 0.9
    lag_ratio = 0.08

    anims = []
    for idx, shard in enumerate(shards):
        try:
            side = -1 if idx < (len(shards) / 2) else 1
            angle_deg = side * (random.uniform(18, 55))
            angle = angle_deg * DEGREES
            horiz_shift = side * scene.camera.frame_width * random.uniform(0.8, 1.3)
            vert_shift = scene.camera.frame_height * random.uniform(-0.25, 0.25)
            shift_vec = RIGHT * horiz_shift + UP * vert_shift
            anim = shard.animate.rotate(angle).shift(shift_vec)
            anims.append(anim)
        except Exception:
            anims.append(FadeOut(shard))

    try:
        scene.play(LaggedStart(*anims, lag_ratio=lag_ratio), run_time=max(0.6, total_shard_time))
    except Exception:
        try:
            scene.play(LaggedStart(*[FadeOut(s) for s in shards], lag_ratio=lag_ratio), run_time=0.8)
        except Exception:
            pass

    for s in shards:
        try:
            scene.remove(s)
        except Exception:
            pass

    try:
        scene.play(FadeIn(author_mobject), run_time=0.7)
    except Exception:
        try:
            scene.add(author_mobject)
        except Exception:
            pass

def style_kinetic(scene, quote_mobject, author_mobject, sync_duration=None, raw_text=None):
    scene.add(quote_mobject)
    run = min(sync_duration * 0.45, 3.0) if sync_duration else 2.0
    try:
        scene.play(Write(quote_mobject), run_time=run)
    except Exception:
        scene.play(FadeIn(quote_mobject), run_time=min(1.0, run))
    try:
        scene.play(quote_mobject.animate.scale(1.06).set_color_by_gradient(BLUE, PURPLE), run_time=0.45)
        scene.play(quote_mobject.animate.scale(1/1.06).set_color_by_gradient(WHITE, YELLOW), run_time=0.35)
    except Exception:
        pass
    scene.play(FadeIn(author_mobject), run_time=0.6)

def style_pop_and_bounce(scene, quote_mobject, author_mobject, sync_duration=None, raw_text=None):
    q_copy = quote_mobject.copy()
    q_copy.scale(0.85)
    scene.add(q_copy)
    try:
        scene.play(FadeIn(q_copy), run_time=0.4)
        scene.play(q_copy.animate.scale(1.12).set_color_by_gradient(YELLOW, ORANGE), run_time=0.5)
        scene.play(q_copy.animate.scale(1/1.12), run_time=0.35)
    except Exception:
        scene.play(FadeIn(q_copy), run_time=0.9)
    scene.play(FadeIn(author_mobject), run_time=0.6)
    try:
        scene.remove(quote_mobject)
        scene.add(q_copy)
    except Exception:
        pass

def style_neon_glow(scene, quote_mobject, author_mobject, sync_duration=None, raw_text=None):
    glow = _glowify(quote_mobject, layers=3)
    try:
        glow.move_to(quote_mobject.get_center())
        scene.add(glow)
        scene.play(FadeIn(glow, shift=DOWN), run_time=min(sync_duration * 0.6, 3.5) if sync_duration else 1.5)
    except Exception:
        scene.add(quote_mobject)
        scene.play(FadeIn(quote_mobject), run_time=min(1.2, sync_duration * 0.4) if sync_duration else 1.0)
    scene.play(FadeIn(author_mobject), run_time=0.6)

_ANIM_STYLES = [
    style_handwriting,
    style_wordbyword,
    style_mask_reveal,
    style_kinetic,
    style_pop_and_bounce,
    style_neon_glow,
]

def play_random_text_style(scene, quote_mobject, author_mobject, sync_duration=None, raw_text=None):
    style = random.choice(_ANIM_STYLES)
    logging.info(f"Selected text animation style: {style.__name__}")
    try:
        style(scene, quote_mobject, author_mobject, sync_duration=sync_duration, raw_text=raw_text)
    except Exception as e:
        logging.warning(f"Selected style {style.__name__} failed: {e}. Falling back to simple fade.")
        scene.add(quote_mobject)
        scene.play(FadeIn(quote_mobject), run_time=min(1.2, sync_duration * 0.2) if sync_duration else 1.0)
        scene.play(FadeIn(author_mobject), run_time=0.7)

    if random.random() < 0.35:
        try:
            left = quote_mobject.get_left()
            right = quote_mobject.get_right()
            underline = Line(left + DOWN * 0.22, right + DOWN * 0.22, stroke_width=3)
            underline.set_opacity(0.0)
            scene.add(underline)
            scene.play(underline.animate.set_opacity(1.0), run_time=0.5)
            scene.play(FadeOut(underline), run_time=0.4)
        except Exception:
            pass

# ---------------------
# End randomized style integration
# ---------------------

class BaseQuoteScene(_LockSafeScene):
    """Base class to apply consistent visual and audio effects to all scenes."""
    
    def apply_background_effects(self):
        """Applies a gradient background transition."""
        background = Rectangle(width=config.frame_width, height=config.frame_height)
        background.set_color_by_gradient(BLUE, PURPLE, RED)
        self.add(background)
        self.play(background.animate.set_color_by_gradient(GREEN, BLUE), run_time=3)
        return background

    def apply_audio_effects(self, total_duration):
        """Loops background audio for the entire scene duration."""
        looped_effect = loop_sound(pick_music() or cool_effect_file, target_duration=total_duration)
        if looped_effect:
            self.add_sound(looped_effect, gain=-10)

    def apply_text_effects(self, quote_mobject, author_mobject, sync_duration=None):
        raw_text = None
        try:
            if hasattr(quote_mobject, "get_text"):
                raw_text = quote_mobject.get_text()
            elif hasattr(quote_mobject, "text"):
                raw_text = quote_mobject.text
        except Exception:
            raw_text = None

        play_random_text_style(self, quote_mobject, author_mobject, sync_duration=sync_duration, raw_text=raw_text)

class AnimatedQuoteWithBackground(BaseQuoteScene):
    """Scene with a cat background, continuous sound effects, and a voiceover synchronized with the quote animation."""
    
    def construct(self):
        quote_data = fetch_quote()
        quote_text = f"\"{quote_data['quote']}\""
        quote_author = f"- {quote_data['author']}"
        
        audio_file = fetch_voiceover(quote_text, voice_api_key)
        if audio_file and os.path.exists(audio_file):
            voiceover_duration = get_audio_duration(audio_file)
            total_duration = voiceover_duration if voiceover_duration and voiceover_duration > 0 else 7
            self.add_sound(audio_file, gain=VOICE_GAIN_DB)
        else:
            total_duration = 7
            voiceover_duration = total_duration
        
        looped_effect = loop_sound(pick_music() or cool_effect_file, target_duration=total_duration)
        if looped_effect and os.path.exists(looped_effect):
            self.add_sound(looped_effect, gain=0)
        else:
            logging.info("No background sound available; continuing without it.")
        
        background = Rectangle(width=config.frame_width, height=config.frame_height)
        background.set_color_by_gradient(BLUE, PURPLE, RED)
        self.add(background)
        _cover = None
        if _fast_mode():
            # the gradient Rectangle has no fill, so the opening frames are black with a coloured outline;
            # keep them black on the transparent layer until the image takes over
            _cover = Rectangle(width=config.frame_width, height=config.frame_height,
                               fill_color=BLACK, fill_opacity=1, stroke_width=0)
            _cover.set_z_index(-5)
            self.add(_cover)
        
        self.play(background.animate.set_color_by_gradient(GREEN, BLUE), run_time=0.5)
        
        image_path = fetch_cat_image(cat_api_key)
        if image_path and os.path.exists(image_path):
            if _fast_mode() and _image_covers_frame(image_path):
                self.remove(background, _cover)  # ffmpeg draws the image; the text layer stays transparent
                self._qe_bg_image = image_path
            else:
                bg_image = ImageMobject(image_path).scale_to_fit_width(self.camera.frame_width)
                self.add(bg_image)
        
        quote_mobject, author_mobject = create_quote_mobjects(
            quote_text, quote_author, self.camera.frame_width, self.camera.frame_height
        )
        quote_mobject.move_to(UP * 0.5)
        author_mobject.next_to(quote_mobject, DOWN, buff=0.5)
        
        self.apply_text_effects(quote_mobject, author_mobject, sync_duration=voiceover_duration)
        cta_mobject = create_cta_mobject(self.camera.frame_width)
        self.play(FadeIn(cta_mobject, shift=UP), run_time=CTA_TIME)
        
        self.wait(total_duration)

class EducationCatQuoteScene(BaseQuoteScene):
    """New enhancement scene: Curated education quote overlaying a popular cat image background."""
    
    def construct(self):
        quote_data = fetch_education_quote()
        quote_text = f"\"{quote_data['quote']}\""
        quote_author = f"- {quote_data['author']}"
        
        audio_file = fetch_voiceover(quote_text, voice_api_key)
        if audio_file and os.path.exists(audio_file):
            voiceover_duration = get_audio_duration(audio_file)
            total_duration = voiceover_duration if voiceover_duration and voiceover_duration > 0 else 7
            self.add_sound(audio_file, gain=VOICE_GAIN_DB)
        else:
            total_duration = 7
            voiceover_duration = total_query_duration = total_duration
        
        looped_effect = loop_sound(pick_music() or cool_effect_file, target_duration=total_duration)
        if looped_effect and os.path.exists(looped_effect):
            self.add_sound(looped_effect, gain=0)
        else:
            logging.info("No background sound available; continuing without it.")
        
        background = Rectangle(width=config.frame_width, height=config.frame_height)
        background.set_color_by_gradient(BLUE, PURPLE, RED)
        self.add(background)
        _cover = None
        if _fast_mode():
            # the gradient Rectangle has no fill, so the opening frames are black with a coloured outline;
            # keep them black on the transparent layer until the image takes over
            _cover = Rectangle(width=config.frame_width, height=config.frame_height,
                               fill_color=BLACK, fill_opacity=1, stroke_width=0)
            _cover.set_z_index(-5)
            self.add(_cover)
        
        self.play(background.animate.set_color_by_gradient(GREEN, BLUE), run_time=0.5)
        
        image_path = fetch_cat_image(cat_api_key)
        if image_path and os.path.exists(image_path):
            if _fast_mode() and _image_covers_frame(image_path):
                self.remove(background, _cover)  # ffmpeg draws the image; the text layer stays transparent
                self._qe_bg_image = image_path
            else:
                bg_image = ImageMobject(image_path).scale_to_fit_width(self.camera.frame_width)
                self.add(bg_image)
        
        quote_mobject, author_mobject = create_quote_mobjects(
            quote_text, quote_author, self.camera.frame_width, self.camera.frame_height
        )
        quote_mobject.move_to(UP * 0.5)
        author_mobject.next_to(quote_mobject, DOWN, buff=0.5)
        
        self.apply_text_effects(quote_mobject, author_mobject, sync_duration=voiceover_duration)
        cta_mobject = create_cta_mobject(self.camera.frame_width)
        self.play(FadeIn(cta_mobject, shift=UP), run_time=CTA_TIME)
        
        self.wait(total_duration)

if __name__ == '__main__':
    pass