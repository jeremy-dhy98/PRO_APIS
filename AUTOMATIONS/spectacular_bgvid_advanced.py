from manim import *
from manim import config
import requests
import logging
import os
import time
from io import BytesIO
from PIL import Image
import numpy as np
import textwrap
from pydub import AudioSegment
import subprocess
import json
import random  
import tempfile  
import shutil
import imageio_ffmpeg
from typing import Optional, Set, List

# Set up logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Load API keys from environment variables safely stripping hidden characters
cat_api_key = os.environ.get("CAT_API_KEY", "").strip() or None
voice_api_key = os.environ.get("VOICE_RSS_API_KEY", "").strip() or None
PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "").strip() or None
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "").strip() or None

# Global variables
quote_data = None
voiceover_file = None
_voiceover_cached_quote = None

# ==========================================================
# PATH RESOLUTIONS & PERFORMANCE ENVIRONMENT CONFIGURATION
# ==========================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Target directories
History = r"C:\Users\Jeremy\Desktop\PROJECTS\TUTOR_001\TUTOR_001\TUTORIALS_MOTIVATION"

SPACE_DIR = r"C:\Users\Jeremy\Desktop\Nature"
SPACE_IMAGE_HISTORY_FILE = os.path.join(History, "downloaded_image_history.json")
SPACE_VIDEO_HISTORY_FILE = os.path.join(History, "downloaded_video_history.json")
NATURE_HISTORY_FILE = os.path.join(History, "downloaded_images.json")

# Categories for fetchers
SPACE_IMAGE_QUERIES = [
    "astronomy", "galaxy vector", "nebula background", 
    "deep space", "cosmos pattern", "stargazing", "milky way"
]

SPACE_VIDEO_CATEGORIES = [
    "space", "galaxy", "stars", "nebula", 
    "astronomy", "cosmos", "night sky"
]

# Default filenames
VIDEO_FILENAME = "46026-447087782_medium.mp4"
SOUND_FILENAME = "subclip.ogg"

VIDEO_PATH = os.path.join(BASE_DIR, VIDEO_FILENAME)
SOUND_PATH = os.path.join(BASE_DIR, SOUND_FILENAME)

# Frames directory and metadata file
# The scene only ever shows the first 150 background frames (a 5 s loop at 30 fps), so only those are extracted.
MAX_BG_FRAMES = 150
FRAMES_DIR = os.path.join(BASE_DIR, "video_frames")
METADATA_PATH = os.path.join(FRAMES_DIR, "frames_meta.json")

# Explicit media directories
BG_VIDEOS_DIR = os.path.join(BASE_DIR, "bg_videos")
BG_SOUNDS_DIR = os.path.join(BASE_DIR, "bg_sounds")

# Ensure directories exist
for d in (BG_VIDEOS_DIR, BG_SOUNDS_DIR, FRAMES_DIR, NATURE_HISTORY_FILE, SPACE_DIR):
    os.makedirs(os.path.dirname(d), exist_ok=True)

# ─── CRITICAL WINDOWS FFmpeg & FFPROBE PATH RESOLUTION ───
try:
    FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
    FFMPEG_DIR = os.path.dirname(FFMPEG_EXE)
    
    os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")
    os.environ["IMAGEIO_FFMPEG_EXE"] = FFMPEG_EXE
    
    AudioSegment.converter = FFMPEG_EXE
    
    ffprobe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    FFPROBE_EXE = os.path.join(FFMPEG_DIR, ffprobe_name)
    
    if os.path.exists(FFPROBE_EXE):
        AudioSegment.ffprobe = FFPROBE_EXE
        logging.info(f"Using FFmpeg and FFprobe binaries via imageio: {FFMPEG_DIR}")
    else:
        AudioSegment.ffprobe = FFMPEG_EXE
        logging.warning("FFmpeg binary found, but specific ffprobe name was missing. Falling back to primary executable pointer.")
except Exception as e:
    FFMPEG_EXE = None
    logging.warning(f"Could not automatically configure dynamic FFmpeg variables via imageio-ffmpeg: {e}")


def _download_stream_to(filepath: str, url: str, headers: Optional[dict] = None, timeout: int = 20) -> bool:
    """Streams a remote URL payload directly to a local file atomically."""
    tmp = filepath + ".tmp"
    try:
        resp = requests.get(url, headers=headers or {}, stream=True, timeout=timeout)
        resp.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception:
                pass
        os.rename(tmp, filepath)
        return True
    except Exception as e:
        logging.warning(f"Download failed for {url}: {e}")
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
        return False


def _create_silent_audio(duration_seconds, out_path):
    """Create a silent mp3 file for fallback use."""
    try:
        duration_seconds = float(duration_seconds)
    except Exception:
        duration_seconds = 4.0
    duration_seconds = max(0.5, duration_seconds)
    ms = int(duration_seconds * 1000)
    silent = AudioSegment.silent(duration=ms)
    silent.export(out_path, format="mp3")
    return out_path

def load_frames_metadata():
    """CACHING DISABLED: always return None"""
    return None

def save_frames_metadata(video_path, mtime):
    """Save metadata about extracted frames."""
    data = {"video_path": video_path, "mtime": mtime}
    try:
        os.makedirs(os.path.dirname(METADATA_PATH), exist_ok=True)
        with open(METADATA_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception as e:
        logging.warning(f"Could not write frames metadata: {e}")

def extract_video_frames(video_file, fps=30):
    """Extracts frames from the given video file using FFmpeg via subprocess."""
    output_dir = FRAMES_DIR
    os.makedirs(output_dir, exist_ok=True)

    if not FFMPEG_EXE:
        logging.warning("FFmpeg executable not configured; cannot extract frames.")
        return []

    try:
        video_mtime = os.path.getmtime(video_file)
    except Exception:
        video_mtime = None

    try:
        if os.path.exists(METADATA_PATH):
            os.remove(METADATA_PATH)
    except Exception:
        pass

    for fname in os.listdir(output_dir):
        if fname.lower().endswith((".png", ".jpg")):
            try:
                os.remove(os.path.join(output_dir, fname))
            except Exception:
                pass
                
    frame_pattern = os.path.join(output_dir, "frame%03d.jpg")
    # Only the frames that are used, at most 1920 px wide, as JPEG (not every frame of the whole clip as PNG).
    command = [FFMPEG_EXE, "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", video_file,
               "-frames:v", str(MAX_BG_FRAMES), "-vf", f"fps={fps},scale='min(1920,iw)':-2", "-q:v", "2", frame_pattern]
    logging.info(f"Extracting frames from video via ffmpeg: fps={fps}")
    try:
        subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    except Exception as e:
        logging.warning(f"ffmpeg extraction failed: {e}")
        return []

    frame_files = [os.path.join(output_dir, f) for f in os.listdir(output_dir) if f.lower().endswith(".jpg")]
    frame_files = sorted(frame_files)
    if frame_files:
        if video_mtime is not None:
            save_frames_metadata(os.path.abspath(video_file), video_mtime)
        logging.info(f"Extracted and cached {len(frame_files)} frames.")
    else:
        logging.warning("No frames extracted; check video file base dimensions.")
    return frame_files

def get_audio_duration(audio_file):
    """Returns the duration (in seconds) of the given audio file using pydub."""
    if not os.path.exists(audio_file):
        logging.warning(f"get_audio_duration: file not found: {audio_file}")
        return None
    try:
        audio = AudioSegment.from_file(audio_file)
        return len(audio) / 1000.0
    except Exception as e:
        logging.warning(f"Could not read audio duration parameters for {audio_file}: {e}")
        return None

def loop_sound(audio_file, target_duration):
    """Loops the given audio file until the target_duration is reached, then trims it."""
    if not audio_file or not os.path.exists(audio_file):
        logging.warning(f"loop_sound: input audio file does not exist: {audio_file}")
        return _create_silent_audio(target_duration, out_path=os.path.join(BASE_DIR, "looped_effect.mp3"))

    base, ext = os.path.splitext(os.path.basename(audio_file))
    looped_name = f"looped_{base}_{int(target_duration)}s.mp3"
    looped_path = os.path.join(BASE_DIR, looped_name)

    if os.path.exists(looped_path):
        try:
            os.remove(looped_path)
            logging.info(f"Removed stale looped audio: {looped_name}")
        except Exception:
            pass

    try:
        audio = AudioSegment.from_file(audio_file)
    except Exception as e:
        logging.error(f"Error loading audio file {audio_file}: {e}")
        return _create_silent_audio(target_duration, out_path=looped_path)

    original_duration = len(audio) / 1000.0
    if original_duration <= 0:
        logging.warning(f"Original audio has zero length string properties: {audio_file}")
        return _create_silent_audio(target_duration, out_path=looped_path)
        
    loops_needed = int(target_duration / original_duration) + 1
    full_audio = audio * loops_needed  
    trimmed_audio = full_audio[:int(target_duration * 1000)]
    try:
        trimmed_audio.export(looped_path, format="mp3")
        logging.info(f"Created looped audio output asset: {looped_name}")
        return looped_path
    except Exception as e:
        logging.error(f"Failed exporting looped audio segment: {e}")
        return _create_silent_audio(target_duration, out_path=looped_path)

def trim_audio(audio_file, max_duration=30):
    """Trims the given audio file to a maximum duration (in seconds)."""
    if not os.path.exists(audio_file):
        logging.warning(f"trim_audio: input audio file does not exist: {audio_file}")
        return None

    base, ext = os.path.splitext(os.path.basename(audio_file))
    trimmed_name = f"trimmed_{base}_{int(max_duration)}s.mp3"
    trimmed_path = os.path.join(BASE_DIR, trimmed_name)

    if os.path.exists(trimmed_path):
        try:
            os.remove(trimmed_path)
            logging.info(f"Removed stale trimmed audio asset configuration: {trimmed_name}")
        except Exception:
            pass

    try:
        audio = AudioSegment.from_file(audio_file)
    except Exception as e:
        logging.error(f"Error loading audio file properties {audio_file}: {e}")
        return _create_silent_audio(max_duration, out_path=trimmed_path)
        
    trimmed_audio = audio[:int(max_duration * 1000)]  
    try:
        trimmed_audio.export(trimmed_path, format="mp3")
        logging.info(f"Created trimmed audio configuration: {trimmed_name}")
        return trimmed_path
    except Exception as e:
        logging.error(f"Failed exporting trimmed audio file structure: {e}")
        return _create_silent_audio(max_duration, out_path=trimmed_path)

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


def fetch_quote(max_attempts=3, timeout=8):
    """A validated quote: ZenQuotes, then DummyJSON, then the local pool. Never empty."""
    global quote_data
    quote_data = get_valid_quote(FALLBACK_QUOTES, max_attempts=max_attempts, timeout=timeout)
    return quote_data

def fetch_voiceover_voicerss(
    quote: str,
    api_key: str,
    max_retries: int = 3,
    retry_delay: float = 3.0,
) -> str:
    """Fetches voiceover for the given quote using VoiceRSS API with retries and timeout protection."""
    global voiceover_file, _voiceover_cached_quote

    #
    # Cleanup previous file handles
    #
    if voiceover_file and os.path.exists(voiceover_file):
        try:
            os.remove(voiceover_file)
        except Exception as e:
            logging.warning(f"Could not clear target location voiceover: {e}")

    if os.path.exists("voiceover.mp3"):
        try:
            os.remove("voiceover.mp3")
        except Exception:
            pass

    voiceover_file = None
    _voiceover_cached_quote = None

    if not api_key:
        logging.warning("VOICE_RSS_API_KEY environment lookup failed; routing silent audio matrix structure.")
        out = _create_silent_audio(4, out_path="voiceover.mp3")
        voiceover_file = out
        _voiceover_cached_quote = quote
        return voiceover_file

    url = "https://api.voicerss.org/"
    params = {
        "key": api_key,
        "hl": "en-us",
        "src": quote,
        "r": "0",
        "c": "mp3",
        "f": "44khz_16bit_stereo",
        "b64": "false",
        "v": "John",
    }

    # (connect_timeout, read_timeout): 10s to connect, 45s to render/stream MP3 payload
    timeout_config = (10, 45)

    for attempt in range(1, max_retries + 1):
        try:
            logging.info(f"Fetching VoiceRSS audio (attempt {attempt}/{max_retries})...")
            response = requests.get(url, params=params, timeout=timeout_config)
            response.raise_for_status()

            # VoiceRSS returns plain-text API error messages (e.g. invalid key or quota exceeded)
            if response.content.startswith(b"ERROR:"):
                error_msg = response.content.decode("utf-8", errors="ignore")
                logging.error(f"VoiceRSS returned API error payload: {error_msg}")
                break

            ct = response.headers.get("Content-Type", "")
            if "audio" not in ct.lower() and not response.content.startswith(b"ID3"):
                logging.error("TTS endpoint engine returned non-audio body headers; dropping payload.")
                break

            if len(response.content) < 1000:
                logging.warning("TTS system returned broken package length; applying safe silent container setup.")
                break

            file_path = "voiceover.mp3"
            with open(file_path, "wb") as f:
                f.write(response.content)

            logging.info(f"Downloaded new voiceover asset cleanly to location: {file_path}")
            voiceover_file = file_path
            _voiceover_cached_quote = quote
            return voiceover_file

        except (requests.exceptions.Timeout, requests.exceptions.RequestException) as e:
            wait_time = retry_delay * attempt
            if attempt >= max_retries:
                logging.error(f"VoiceRSS request failed after {max_retries} attempts: {e}")
                break

            logging.warning(
                f"VoiceRSS attempt {attempt}/{max_retries} timed out or failed: {e}. "
                f"Retrying in {wait_time:.1f}s..."
            )
            time.sleep(wait_time)

        except Exception as e:
            logging.error(f"Error fetching/saving automation audio voiceover modules: {e}")
            break

    #
    # Fallback to silent matrix audio container if retries are exhausted or invalid responses are returned
    #
    out = _create_silent_audio(4, out_path="voiceover.mp3")
    voiceover_file = out
    _voiceover_cached_quote = quote
    return voiceover_file
    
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

VOICE_GAIN_DB = 10          # gain applied to the voice track (VoiceRSS needed a boost; edge-tts does not)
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


def fetch_voiceover(quote, api_key, max_retries=3, retry_delay=3.0):
    """edge-tts first; the original VoiceRSS voice (then silence) is the fallback."""
    global voiceover_file, _voiceover_cached_quote, VOICE_GAIN_DB
    for fn in ("voiceover.mp3", "voiceover.wav"):
        if os.path.exists(fn):
            try:
                os.remove(fn)
            except Exception:
                pass
    if _edge_tts_to_file(_speakable(quote), "voiceover.mp3"):
        voiceover_file = "voiceover.mp3"
        _voiceover_cached_quote = quote
        VOICE_GAIN_DB = EDGE_VOICE_GAIN_DB
        return voiceover_file
    logging.info("edge-tts unavailable; using the VoiceRSS fallback voice.")
    VOICE_GAIN_DB = 10
    return fetch_voiceover_voicerss(quote, api_key, max_retries, retry_delay)


def create_quote_mobjects(quote_text, quote_author, frame_width, frame_height):
    """Creates properly formatted text layout components for Manim render matrix configurations."""
    wrapped_quote = "\n".join(textwrap.wrap(quote_text, width=QUOTE_WRAP_CHARS))
    
    quote_mobject = Paragraph(wrapped_quote, alignment="center", line_spacing=0.6, font_size=QUOTE_FONT_SIZE)
    quote_mobject.set_color_by_gradient(WHITE, YELLOW)
    
    max_width = frame_width * 0.86  
    max_height = frame_height * 0.58  
    quote_mobject.set_width(min(quote_mobject.width, max_width))
    quote_mobject.set_height(min(quote_mobject.height, max_height))
    
    author_mobject = Text(f"- {quote_author}", font_size=AUTHOR_FONT_SIZE)
    author_mobject.set_color(YELLOW)
    
    return quote_mobject, author_mobject


# ==========================================================
# ASTRONOMY IMAGE FETCHER (PORTRAIT / 9:16 BLENDING)
# ==========================================================
def _load_downloaded_image_history(history_file: str = SPACE_IMAGE_HISTORY_FILE) -> set:
    """Reads saved image IDs to guarantee unique downloads with corruption protection."""
    if os.path.exists(history_file):
        if os.path.getsize(history_file) == 0:
            logging.warning(f"Image history file '{history_file}' is empty. Initializing new history.")
            return set()
        
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return set(data) if isinstance(data, list) else set()
        except (json.JSONDecodeError, ValueError) as e:
            logging.warning(f"Image history file is corrupted: {e}. Initializing new history.")
        except Exception as e:
            logging.warning(f"Could not load image history: {e}")
            
    return set()

def _save_downloaded_image_history(history_file: str, history_set: set):
    """Saves updated download history using atomic writing to prevent corruption."""
    temp_file = f"{history_file}.tmp"
    try:
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(list(history_set), f, indent=2)
            
        os.replace(temp_file, history_file)
    except Exception as e:
        logging.warning(f"Could not save image history: {e}")
        if os.path.exists(temp_file):
            try:
                os.remove(temp_file)
            except Exception:
                pass

def fetch_and_save_hd_space_images(
    target_dir: str = SPACE_DIR,
    history_file: str = SPACE_IMAGE_HISTORY_FILE,
    target_count: int = 1
) -> int:
    """
    Fetches unique space/astronomy background images in portrait orientation (9:16)
    for seamless blending with social media video layouts.
    """
    logging.info(f"Initiating Space Image Fetcher (Target: {target_count} -> {target_dir})")
    os.makedirs(target_dir, exist_ok=True)
    
    history = _load_downloaded_image_history(history_file)
    raw_candidates = []
    
    queries = SPACE_IMAGE_QUERIES.copy()
    random.shuffle(queries)

    for query in queries:
        if len(raw_candidates) >= target_count * 5:
            break

        # 1. Query Pexels Photos API (Portrait orientation for vertical video overlays)
        if PEXELS_API_KEY:
            url = "https://api.pexels.com/v1/search"
            headers = {"Authorization": PEXELS_API_KEY}
            params = {
                "query": query, 
                "per_page": 15, 
                "page": 1,
                "orientation": "portrait"
            }
            try:
                resp = requests.get(url, headers=headers, params=params, timeout=10)
                if resp.status_code == 200:
                    photos = resp.json().get("photos", [])
                    for p in photos:
                        img_id = f"pexels_img_{p['id']}"
                        src = p.get("src", {})
                        img_url = src.get("large2x") or src.get("original")
                        if img_url:
                            raw_candidates.append((img_id, img_url))
            except Exception as e:
                logging.warning(f"Failed fetching photos from Pexels for '{query}': {e}")

        # 2. Query Pixabay Images API (Vertical orientation)
        if PIXABAY_API_KEY:
            url = "https://pixabay.com/api/"
            params = {
                "key": PIXABAY_API_KEY,
                "q": query,
                "image_type": "all",
                "orientation": "vertical",
                "order": "popular",
                "per_page": 15,
                "page": 1
            }
            try:
                resp = requests.get(url, params=params, timeout=10)
                if resp.status_code == 200:
                    hits = resp.json().get("hits", [])
                    for h in hits:
                        img_id = f"pixabay_img_{h['id']}"
                        img_url = h.get("largeImageURL") or h.get("fullHDURL") or h.get("imageURL")
                        if img_url:
                            raw_candidates.append((img_id, img_url))
            except Exception as e:
                logging.warning(f"Failed fetching photos from Pixabay for '{query}': {e}")

    if not raw_candidates:
        logging.error("APIs returned ZERO images. Verify API keys or rate limits.")
        return 0

    candidates = [c for c in raw_candidates if c[0] not in history]

    if not candidates and raw_candidates:
        logging.warning("All fetched images were already downloaded! Resetting history pool.")
        history.clear()
        candidates = raw_candidates

    saved_count = 0

    for img_id, img_url in candidates:
        if saved_count >= target_count:
            break

        timestamp = int(time.time())
        filename = f"{img_id}_{timestamp}.jpg"
        filepath = os.path.join(target_dir, filename)

        logging.info(f"Downloading Space Background Image ({saved_count + 1}/{target_count}): {img_url}")
        if _download_stream_to(filepath, img_url):
            history.add(img_id)
            saved_count += 1

    _save_downloaded_image_history(history_file, history)
    logging.info(f"Done! Successfully saved {saved_count} space images to: {target_dir}")
    return saved_count


# ==========================================================
# ASTRONOMY VIDEO FETCHER (PORTRAIT / 9:16)
# ==========================================================
def _load_video_history(history_file: str = SPACE_VIDEO_HISTORY_FILE) -> set:
    if os.path.exists(history_file):
        if os.path.getsize(history_file) == 0:
            logging.warning(f"Video history file '{history_file}' is empty. Initializing new history.")
            return set()
        
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return set(data) if isinstance(data, list) else set()
        except (json.JSONDecodeError, ValueError) as e:
            logging.warning(f"Video history file is corrupted: {e}. Initializing new history.")
        except Exception as e:
            logging.warning(f"Could not load video history: {e}")
            
    return set()

def _save_video_history(history_file: str, history_set: set):
    temp_file = f"{history_file}.tmp"
    try:
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(list(history_set), f, indent=2)
            
        os.replace(temp_file, history_file)
    except Exception as e:
        logging.warning(f"Could not save video history: {e}")
        if os.path.exists(temp_file):
            try:
                os.remove(temp_file)
            except Exception:
                pass

def fetch_space_video(
    target_dir: str = History,
    min_duration: int = 15,
    max_duration: int = 60,
    max_attempts: int = 10
) -> Optional[str]:
    """
    Fetches a popular portrait space/astronomy video (15s–60s) for background composition.
    Returns the file path of the downloaded video, or None if download fails.
    """
    os.makedirs(target_dir, exist_ok=True)
    history_file = SPACE_VIDEO_HISTORY_FILE
    history = _load_video_history(history_file)

    logging.info(f"Searching for space video ({min_duration}s–{max_duration}s) in {target_dir}...")

    shuffled_queries = SPACE_VIDEO_CATEGORIES.copy()
    random.shuffle(shuffled_queries)

    # Strategy 1: Pexels Video API Search
    if PEXELS_API_KEY:
        for query in shuffled_queries[:max_attempts]:
            url = "https://api.pexels.com/videos/search"
            headers = {"Authorization": PEXELS_API_KEY}
            
            for page_num in [1, 2]:
                params = {
                    "query": query,
                    "per_page": 20,
                    "page": page_num,
                    "orientation": "portrait"
                }

                try:
                    resp = requests.get(url, headers=headers, params=params, timeout=12)
                    resp.raise_for_status()
                    videos = resp.json().get("videos", [])

                    for vid in videos:
                        vid_id = f"pexels_vid_{vid.get('id')}"
                        if vid_id in history:
                            continue

                        duration = vid.get("duration", 0)
                        if min_duration <= duration <= max_duration:
                            video_files = vid.get("video_files", [])
                            best_file = next(
                                (vf for vf in video_files if vf.get("quality") == "hd" and vf.get("file_type") == "video/mp4"),
                                video_files[0] if video_files else None
                            )

                            if best_file and best_file.get("link"):
                                download_url = best_file["link"]
                                filename = f"{vid_id}_{query}.mp4"
                                filepath = os.path.join(SPACE_DIR, filename)

                                logging.info(f"Found Pexels space video ('{query}', {duration}s, ID: {vid_id}). Downloading...")
                                
                                if _download_stream_to(filepath, download_url, headers=headers):
                                    history.add(vid_id)
                                    _save_video_history(history_file, history)
                                    return filepath

                except Exception as e:
                    logging.warning(f"Pexels video fetch attempt for query '{query}' failed: {e}")

    # Strategy 2: Pixabay Video API Fallback
    if PIXABAY_API_KEY:
        for query in shuffled_queries[:max_attempts]:
            url = "https://pixabay.com/api/videos/"
            
            for page_num in [1, 2]:
                params = {
                    "key": PIXABAY_API_KEY,
                    "q": query,
                    "order": "popular",
                    "per_page": 20,
                    "page": page_num
                }

                try:
                    resp = requests.get(url, params=params, timeout=12)
                    resp.raise_for_status()
                    hits = resp.json().get("hits", [])

                    for hit in hits:
                        vid_id = f"pixabay_vid_{hit.get('id')}"
                        if vid_id in history:
                            continue

                        duration = hit.get("duration", 0)
                        if min_duration <= duration <= max_duration:
                            videos_data = hit.get("videos", {})
                            video_info = videos_data.get("large") or videos_data.get("medium") or videos_data.get("small")
                            
                            if video_info and video_info.get("url"):
                                download_url = video_info["url"]
                                filename = f"{vid_id}_{query}.mp4"
                                filepath = os.path.join(SPACE_DIR, filename)

                                logging.info(f"Found Pixabay space video ('{query}', {duration}s, ID: {vid_id}). Downloading...")
                                
                                if _download_stream_to(filepath, download_url):
                                    history.add(vid_id)
                                    _save_video_history(history_file, history)
                                    return filepath

                except Exception as e:
                    logging.warning(f"Pixabay video fetch attempt for query '{query}' failed: {e}")

    logging.error(f"No new space videos matched the duration criteria ({min_duration}s–{max_duration}s).")
    return None
    
def fetch_pexels_video(query="nature", per_page=15):
    """Fetch a random short video from Pexels matching `query`."""
    if not PEXELS_API_KEY:
        logging.warning("PEXELS_API_KEY environment mapping missing; bypassing query configuration.")
        return None
    search_url = "https://api.pexels.com/videos/search"
    headers = {"Authorization": PEXELS_API_KEY}
    params = {"query": query, "per_page": per_page, "page": 1}
    try:
        resp = requests.get(search_url, headers=headers, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logging.warning(f"Pexels network query module search failed: {e}")
        return None

    videos = data.get("videos", [])
    if not videos:
        return None

    random.shuffle(videos)
    for choice in videos:
        video_files = choice.get("video_files", [])
        if not video_files:
            continue

        file_url = None
        for vf in video_files:
            q = vf.get("quality")
            if not isinstance(q, str):
                continue
            if q and "sd" in q.lower() and vf.get("link"):
                file_url = vf["link"]
                break
        if not file_url:
            candidates = [vf.get("link") for vf in video_files if vf.get("link")]
            if candidates:
                file_url = random.choice(candidates)
        if not file_url:
            continue

        local_filename = os.path.join(BASE_DIR, "pexels_bg.mp4")
        try:
            logging.info(f"Downloading background video configuration via Pexels server: {file_url}")
            success = _download_stream_to(local_filename, file_url, headers=headers)
            if success:
                return local_filename
        except Exception as e:
            logging.warning(f"Failed handling specific media data streams: {e}")
            continue
    return None

def fetch_pixabay_video(query="nature", per_page=20):
    """Fetch one video from Pixabay for `query` and save to local file."""
    if not PIXABAY_API_KEY:
        logging.info("PIXABAY_API_KEY environment target empty; passing engine setup sequence.")
        return None
    url = "https://pixabay.com/api/videos/"
    params = {"key": PIXABAY_API_KEY, "q": query, "per_page": per_page}
    try:
        resp = requests.get(url, params=params, timeout=12)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logging.warning(f"Pixabay server query modules search dropped: {e}")
        return None

    hits = data.get("hits", [])
    if not hits:
        return None

    random.shuffle(hits)
    for hit in hits:
        vids = hit.get("videos", {})
        file_url = None
        for size in ("medium", "large", "small", "tiny"):
            if vids.get(size) and vids[size].get("url"):
                file_url = vids[size]["url"]
                break
        if not file_url:
            continue
        local_filename = os.path.join(BASE_DIR, "pixabay_bg.mp4")
        logging.info(f"Pixabay download link resolved, capturing content streams: {file_url}")
        success = _download_stream_to(local_filename, file_url)
        if success and os.path.exists(local_filename):
            return local_filename
    return None

def fetch_background_video_for_topic(topic="nature"):
    logging.info(f"Attempting to fetch fresh background video for topic: '{topic}'")
    p = fetch_pexels_video(topic)
    if p:
        logging.info("Successfully fetched background source target using Pexels layer engines.")
        return p
    q = fetch_pixabay_video(topic)
    if q:
        logging.info("Successfully fetched background source target using Pixabay layer engines.")
        return q
    logging.warning(f"Could not gather online live video backgrounds mapping for item '{topic}'. Defaulting to local media assets storage.")
    return None


class AnimatedQuoteWithBackground(_LockSafeScene):
    def construct(self):
        total_duration = 7

        # ── Trigger HD Space Image & Video Fetch ──
        space_video_file = None
        try:
            pass
            # fetch_and_save_hd_space_images(target_count=1)
            space_video_file = fetch_space_video(target_dir=SPACE_DIR)
        except Exception as e:
            logging.warning(f"HD image/video fetch step failed: {e}")

        def _remove_path_safe(path):
            try:
                if os.path.islink(path) or os.path.isfile(path):
                    os.remove(path)
                elif os.path.isdir(path):
                    shutil.rmtree(path)
            except Exception:
                pass

        def _clear_media_dir(dirpath, preserve_names=()):
            if not os.path.isdir(dirpath):
                return
            for name in os.listdir(dirpath):
                if name in preserve_names:
                    logging.info(f"Preserving explicit module file target: {os.path.join(dirpath, name)}")
                    continue
                _remove_path_safe(os.path.join(dirpath, name))

        logging.info("Clearing previous background files & frames (inside designated media dirs only).")
        preserve_name = os.path.basename(SOUND_PATH)
        _clear_media_dir(BG_VIDEOS_DIR, preserve_names=())
        _clear_media_dir(BG_SOUNDS_DIR, preserve_names=(preserve_name,))
        _clear_media_dir(FRAMES_DIR, preserve_names=())

        for tmp_name in ("pexels_bg.mp4", "pixabay_bg.mp4"):
            tmp_path = os.path.join(BASE_DIR, tmp_name)
            if os.path.exists(tmp_path):
                _remove_path_safe(tmp_path)

        # Quote and Voiceover Logic
        quote_info = fetch_quote()
        raw = quote_info.get('quote') or pick_fallback_quote()['quote']
        display_q = f'"{raw}"'
        author = quote_info.get('author', 'Unknown')

        audio = fetch_voiceover(raw, voice_api_key)

        measured_voice_dur = None
        if audio and os.path.exists(audio):
            try:
                measured_voice_dur = AudioSegment.from_file(audio).duration_seconds
                logging.info(f"Measured voiceover duration tracking logic output: {measured_voice_dur:.2f}s")
            except Exception as e:
                logging.warning(f"Could not calculate precise tracking lengths directly from metadata: {e}")
                measured_voice_dur = None

        if measured_voice_dur and measured_voice_dur > 0:
            total_duration = float(measured_voice_dur) + 0.25
            if total_duration > 120:
                total_duration = 120.0
            logging.info(f"Scene total_duration set from voiceover file content specifications: {total_duration:.2f}s")
        else:
            logging.info(f"Using default total_duration matrix layout: {total_duration:.2f}s")

        # make room for the CTA: 2 + 1 + 0.8 + 0.8 (original animations) + CTA fade-in + hold
        total_duration = max(total_duration, 2.0 + 1.0 + 0.8 + 0.8 + CTA_TIME + CTA_HOLD)

        # random track from the "music" folder, else the original subclip.ogg
        bed_sound = pick_music() or (SOUND_PATH if os.path.exists(SOUND_PATH) else None)
        if bed_sound:
            try:
                looped_effect = loop_sound(bed_sound, total_duration)
                if looped_effect and os.path.exists(looped_effect):
                    self.add_sound(looped_effect, gain=-10)
            except Exception as e:
                logging.warning(f"Background sound loading pipeline failed on timeline integration step: {e}")
        else:
            logging.warning(f"Background ambient tracking sound module file not detected at pathway location: {SOUND_PATH}")

        # Resolve Background Video File
        if space_video_file and os.path.exists(space_video_file):
            video_background_file = space_video_file
        else:
            env_topic = os.environ.get("BG_QUERY", None)
            if env_topic:
                chosen_topic = env_topic.strip()
                logging.info(f"BG_QUERY parameter loaded explicitly via system env: '{chosen_topic}'")
            else:
                chosen_topic = random.choice(["nature", "birds", "art", "space"])
                logging.info(f"No specific environment BG_QUERY parsed. Random fallback selection applied: '{chosen_topic}'")

            fetched_video = fetch_background_video_for_topic(chosen_topic)
            video_background_file = fetched_video if (fetched_video and os.path.exists(fetched_video)) else VIDEO_PATH

        # Break Media Into Constituent Images
        if _fast_mode():
            # ffmpeg reads the video directly: no frame extraction, no per-frame background drawing in Manim
            self._qe_bg_video = video_background_file if os.path.exists(video_background_file) else None
            video_frames = []
        else:
            video_frames = extract_video_frames(video_background_file, fps=30)
        
        bg_frames = video_frames[:MAX_BG_FRAMES] if video_frames else []
        if not bg_frames and not _fast_mode():
            logging.error("No background frames available. Scene will drop visual backdrop channels.")

        if bg_frames:
            # One ImageMobject only (it used to build 150 of them up front, ~1 GB of memory and seconds of start-up).
            bg_container = ImageMobject(bg_frames[0]).scale_to_fit_width(config.frame_width)
            bg_container.set_z_index(-10)
            self.add(bg_container)
            _last_idx = {"v": -1}

            def rapid_image_swap(mob, dt):
                # Runs on EVERY rendered frame, but the background only changes 15 times per second:
                # read a frame only when the index really changes and swap the pixels in place.
                swap_speed = 15
                time_val = getattr(self.renderer, 'time', 0) if hasattr(self, 'renderer') else 0
                index = int((time_val * swap_speed) % len(bg_frames))
                if index == _last_idx["v"]:
                    return
                _last_idx["v"] = index
                mob.pixel_array = np.array(Image.open(bg_frames[index]).convert("RGBA"))

            bg_container.add_updater(rapid_image_swap)

        # Mobjects setup
        q_mobj, a_mobj = create_quote_mobjects(display_q, author, self.camera.frame_width, self.camera.frame_height)
        q_mobj.move_to(UP * 0.5)
        a_mobj.next_to(q_mobj, DOWN, buff=0.4)
        cta_mobj = create_cta_mobject(self.camera.frame_width)

        # Render voice track layers onto processing tracks
        if audio and os.path.exists(audio):
            try:
                voice_len = AudioSegment.from_file(audio).duration_seconds
            except Exception:
                voice_len = None
            if voice_len and voice_len > total_duration + 0.001:
                trimmed = trim_audio(audio, max_duration=total_duration)
                if trimmed and os.path.exists(trimmed):
                    self.add_sound(trimmed, gain=VOICE_GAIN_DB)
            else:
                self.add_sound(audio, gain=VOICE_GAIN_DB)

        # Text Animations Timeline
        time_write = 2.0
        time_color = 1.0
        time_scale = 0.8
        time_author = 0.8

        self.play(Write(q_mobj), run_time=time_write)
        self.play(q_mobj.animate.set_color_by_gradient(BLUE, PURPLE), run_time=time_color)
        self.play(q_mobj.animate.scale(1.1), run_time=time_scale)
        self.play(FadeIn(a_mobj, shift=UP), run_time=time_author)
        self.play(FadeIn(cta_mobj, shift=UP), run_time=CTA_TIME)

        time_used = time_write + time_color + time_scale + time_author + CTA_TIME
        remaining_time = total_duration - time_used

        if remaining_time > 1e-6:
            self.wait(remaining_time)
        else:
            logging.info(f"Skipping wait layout block. Render steps fully match audio tracks (remaining={remaining_time})")

if __name__ == '__main__':
    if os.environ.get("AUTO_PREEXTRACT", "0") in ("1", "true", "yes"):
        if os.path.exists(VIDEO_PATH):
            extract_video_frames(VIDEO_PATH, fps=30)