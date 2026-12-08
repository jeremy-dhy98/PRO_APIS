import time
from manim import *
import requests
import logging
import json
import os
import textwrap
import subprocess
import re
import wave
from pydub import AudioSegment
import random
import shutil
from PIL import Image
import numpy as np
import imageio_ffmpeg


# Set up logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Load API keys from environment variables
cat_api_key = (os.environ.get("CAT_API_KEY") or "").strip()
voice_api_key = (os.environ.get("VOICE_RSS_API_KEY") or "").strip()
PIXABAY_API_KEY = (os.environ.get("PIXABAY_API_KEY") or "").strip()
PEXELS_API_KEY = (os.environ.get("PEXELS_API_KEY") or "").strip()

# Directories and filenames
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BG_VIDEOS_DIR = os.environ.get("BG_VIDEOS_DIR", os.path.join(BASE_DIR, "bg_videos"))
BG_SOUNDS_DIR = os.environ.get("BG_SOUNDS_DIR", os.path.join(BASE_DIR, "bg_sounds"))
FRAMES_DIR = os.path.join(BASE_DIR, "video_frames")
# The scene only ever shows the first 150 background frames (a 5 s loop at 30 fps), so only those are extracted.
MAX_BG_FRAMES = 150
EXPECTED_VIDEO = os.path.normpath(os.path.join(BASE_DIR, "219305_tiny.mp4"))
EXPECTED_SOUND = os.path.normpath(os.path.abspath(os.path.join(BASE_DIR, "subclip.ogg")))
CAT_IMAGE_FILENAME = "cat_image.jpg"


# Target directory for the 5 new HD Nature images
NATURE_IMAGES_DIR = r"C:\Users\Jeremy\Desktop\Nature"
History = r"C:\Users\Jeremy\Desktop\PROJECTS\TUTOR_001\TUTOR_001\TUTORIALS_MOTIVATION"

history_file = os.path.join(History,"downloaded_video_history.json")  


os.makedirs(BG_VIDEOS_DIR, exist_ok=True)
os.makedirs(BG_SOUNDS_DIR, exist_ok=True)
os.makedirs(FRAMES_DIR, exist_ok=True)

# Configure FFmpeg for pydub and subprocess use
try:
    FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
    os.environ["IMAGEIO_FFMPEG_EXE"] = FFMPEG_EXE
    os.environ["PATH"] = os.path.dirname(FFMPEG_EXE) + os.pathsep + os.environ.get("PATH", "")
    AudioSegment.converter = FFMPEG_EXE
    logging.info(f"Using FFmpeg binary: {FFMPEG_EXE}")
except Exception as e:
    FFMPEG_EXE = None
    logging.warning(f"Could not configure FFmpeg via imageio-ffmpeg: {e}")

TOPIC_CHOICES = ["nature", "birds", "art"]

quote_data = None
voiceover_file = None
_voiceover_cached_quote = None

def _write_silent_wav(duration_seconds, out_path):
    """Create a silent WAV file using only the standard library."""
    try:
        duration_seconds = max(0.5, float(duration_seconds))
    except Exception:
        duration_seconds = 0.5

    if not out_path.lower().endswith(".wav"):
        out_path = os.path.splitext(out_path)[0] + ".wav"

    sample_rate = 44100
    n_channels = 1
    sampwidth = 2  # 16-bit PCM
    n_frames = int(duration_seconds * sample_rate)
    silence = b"\x00\x00" * n_frames * n_channels

    with wave.open(out_path, "wb") as wf:
        wf.setnchannels(n_channels)
        wf.setsampwidth(sampwidth)
        wf.setframerate(sample_rate)
        wf.writeframes(silence)

    return out_path

def _download_stream_to(path, url, headers=None, timeout=30):
    tmp = path + ".part"
    try:
        with requests.get(url, stream=True, headers=(headers or {}), timeout=timeout) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass
        os.rename(tmp, path)
        logging.info(f"Saved downloaded file to {path}")
        return True
    except Exception as e:
        logging.warning(f"Download failed for {url}: {e}")
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False

# =========================================================================
# APOD & NATURE BLEND: Search Queries & Helper Configs
# =========================================================================

# Queries engineered to bridge deep-space/APOD aesthetics with terrestrial nature
COSMIC_NATURE_QUERIES = [
    "milky way landscape",
    "aurora borealis nature",
    "night sky mountains",
    "astrophotography landscape",
    "starry night lake",
    "cosmic landscape",
    "stargazing forest",
    "celestial night sky",
    "nebula horizon"
]

COSMIC_ILLUSTRATION_QUERIES = [
    "celestial botanical",
    "cosmic nature illustration",
    "starry sky background",
    "astronomy nature art",
    "galaxy floral background",
    "night sky vector"
]

# Helper functions for history tracking
def _load_download_history(history_file):
    if os.path.exists(history_file):
        try:
            with open(history_file, "r") as f:
                return set(json.load(f))
        except Exception as e:
            logging.warning(f"Could not load download history: {e}")
    return set()

def _save_download_history(history_file, history_set):
    try:
        with open(history_file, "w") as f:
            json.dump(list(history_set), f, indent=2)
    except Exception as e:
        logging.warning(f"Could not save download history: {e}")


# =========================================================================
# 1. FETCH COSMIC NATURE HD IMAGES (APOD + Nature Blend)
# =========================================================================

def fetch_hd_nature_images(target_dir=NATURE_IMAGES_DIR, num_images=1):
    """
    Fetches unique HD nature images that blend seamlessly with APOD space themes 
    (Milky Way, Auroras, Night Skies, Astrophotography) to feed AI caption generators.
    """
    os.makedirs(target_dir, exist_ok=True)
    history_file = os.path.join(target_dir, "downloaded_history.json")
    downloaded_ids = _load_download_history(history_file)

    logging.info(f"Fetching {num_images} APOD-blended HD cosmic nature images into {target_dir}...")

    images_downloaded = 0
    queries = COSMIC_NATURE_QUERIES.copy()
    random.shuffle(queries)

    # 1. Pexels API (Searches highest-ranked astrophotography & cosmic nature shots)
    if PEXELS_API_KEY and images_downloaded < num_images:
        search_url = "https://api.pexels.com/v1/search"
        headers = {"Authorization": PEXELS_API_KEY}
        
        for q in queries:
            if images_downloaded >= num_images:
                break
            
            params = {"query": q, "per_page": 15, "page": 1}
            try:
                resp = requests.get(search_url, headers=headers, params=params, timeout=12)
                resp.raise_for_status()
                photos = resp.json().get("photos", [])

                for photo in photos:
                    if images_downloaded >= num_images:
                        break

                    photo_id = f"pexels_cosmic_{photo.get('id')}"
                    if photo_id in downloaded_ids:
                        continue

                    img_url = photo.get("src", {}).get("large2x") or photo.get("src", {}).get("original")
                    if img_url:
                        # Retain query context in filename to assist AI caption pipelines if parsed
                        safe_q = q.replace(" ", "_")
                        filename = f"{photo_id}_{safe_q}.jpg"
                        filepath = os.path.join(target_dir, filename)
                        
                        if _download_stream_to(filepath, img_url, headers=headers):
                            downloaded_ids.add(photo_id)
                            images_downloaded += 1
            except Exception as e:
                logging.warning(f"Pexels search failed for query '{q}': {e}")

    # 2. Pixabay API Fallback (Explicitly targeting high-resolution popular astrophotography)
    if images_downloaded < num_images and PIXABAY_API_KEY:
        url = "https://pixabay.com/api/"
        
        for q in queries:
            if images_downloaded >= num_images:
                break

            params = {
                "key": PIXABAY_API_KEY,
                "q": q,
                "image_type": "photo",
                "orientation": "horizontal",
                "order": "popular",
                "min_width": 1920,
                "page": 1,
                "per_page": 20
            }
            try:
                resp = requests.get(url, params=params, timeout=12)
                resp.raise_for_status()
                hits = resp.json().get("hits", [])

                for hit in hits:
                    if images_downloaded >= num_images:
                        break

                    hit_id = f"pixabay_cosmic_{hit.get('id')}"
                    if hit_id in downloaded_ids:
                        continue

                    img_url = hit.get("largeImageURL")
                    if img_url:
                        safe_q = q.replace(" ", "_")
                        filename = f"{hit_id}_{safe_q}.jpg"
                        filepath = os.path.join(target_dir, filename)
                        
                        if _download_stream_to(filepath, img_url):
                            downloaded_ids.add(hit_id)
                            images_downloaded += 1
            except Exception as e:
                logging.warning(f"Pixabay search failed for query '{q}': {e}")

    _save_download_history(history_file, downloaded_ids)

    if images_downloaded > 0:
        logging.info(f"Successfully saved {images_downloaded} new cosmic/APOD-blended images to {target_dir}")
    else:
        logging.warning("No new images downloaded (top APOD-nature results may have already been retrieved).")


# =========================================================================
# 2. FETCH CELESTIAL & BOTANICAL ILLUSTRATIONS / VECTORS
# =========================================================================

def fetch_hd_nature_images2(target_dir=r"C:\Users\Jeremy\Desktop\Nature_Illustrations", num_images=1):
    """Fetches unique celestial, astronomy, and botanical background vectors/illustrations."""
    os.makedirs(target_dir, exist_ok=True)
    logging.info(f"Fetching {num_images} new celestial/botanical background illustrations into {target_dir}...")

    images_downloaded = 0
    query = random.choice(COSMIC_ILLUSTRATION_QUERIES)
    page_num = random.randint(1, 5) 

    # Pexels API
    if PEXELS_API_KEY:
        search_url = "https://api.pexels.com/v1/search"
        headers = {"Authorization": PEXELS_API_KEY}
        params = {"query": f"{query} illustration", "per_page": 15, "page": page_num}
        try:
            resp = requests.get(search_url, headers=headers, params=params, timeout=12)
            resp.raise_for_status()
            photos = resp.json().get("photos", [])
            random.shuffle(photos)
            
            for photo in photos:
                if images_downloaded >= num_images:
                    break
                img_url = photo.get("src", {}).get("large2x") or photo.get("src", {}).get("original")
                if img_url:
                    unique_filename = f"pexels_celestial_{int(time.time())}_{random.randint(1000,9999)}.jpg"
                    filepath = os.path.join(target_dir, unique_filename)
                    if _download_stream_to(filepath, img_url, headers=headers):
                        images_downloaded += 1
        except Exception as e:
            logging.warning(f"Pexels illustration search failed: {e}")

    # Pixabay API Search
    if images_downloaded < num_images and PIXABAY_API_KEY:
        image_type = random.choice(["illustration", "vector"])
        url = "https://pixabay.com/api/"
        params = {
            "key": PIXABAY_API_KEY,
            "q": query,
            "image_type": image_type,
            "orientation": "horizontal",
            "min_width": 1920,
            "page": random.randint(1, 5),
            "per_page": 20
        }
        try:
            resp = requests.get(url, params=params, timeout=12)
            resp.raise_for_status()
            hits = resp.json().get("hits", [])
            random.shuffle(hits)

            for hit in hits:
                if images_downloaded >= num_images:
                    break
                img_url = hit.get("largeImageURL")
                if img_url:
                    unique_filename = f"pixabay_celestial_{image_type}_{int(time.time())}_{random.randint(1000,9999)}.jpg"
                    filepath = os.path.join(target_dir, unique_filename)
                    if _download_stream_to(filepath, img_url):
                        images_downloaded += 1
        except Exception as e:
            logging.warning(f"Pixabay illustration search failed: {e}")

    if images_downloaded > 0:
        logging.info(f"Successfully saved {images_downloaded} celestial/botanical illustrations to {target_dir}")
    else:
        logging.warning("Could not fetch illustrations.")


# =========================================================================
# 3. FETCH COSMIC NATURE VIDEOS (Night Sky / Aurora Timelapses)
# =========================================================================

def _load_video_history(history_file: str) -> set:
    if os.path.exists(history_file):
        try:
            with open(history_file, "r") as f:
                return set(json.load(f))
        except Exception as e:
            logging.warning(f"Could not load video history: {e}")
    return set()

def _save_video_history(history_file: str, history_set: set):
    try:
        with open(history_file, "w") as f:
            json.dump(list(history_set), f, indent=2)
    except Exception as e:
        logging.warning(f"Could not save video history: {e}")

def fetch_nature_video(
    target_dir: str = r"C:\Users\Jeremy\Desktop\PROJECTS\TUTOR_001\TUTOR_001\TUTORIALS_MOTIVATION",
    min_duration: int = 45,
    max_duration: int = 90,
    max_attempts: int = 10
) -> str | None:
    """
    Fetches high-performing night sky, aurora, or Milky Way timelapses (45s-90s)
    to match APOD themes and pair cleanly with AI voiceovers/captions.
    """
    os.makedirs(target_dir, exist_ok=True)
    history_file = os.path.join(target_dir, "downloaded_video_history.json")
    history = _load_video_history(history_file)

    logging.info(f"Searching for popular APOD-aligned nature video ({min_duration}s–{max_duration}s)...")

    shuffled_queries = COSMIC_NATURE_QUERIES.copy()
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
                    "orientation": "portrait"  # Ideal for vertical short-form posts
                }

                try:
                    resp = requests.get(url, headers=headers, params=params, timeout=12)
                    resp.raise_for_status()
                    videos = resp.json().get("videos", [])

                    for vid in videos:
                        vid_id = f"pexels_vid_cosmic_{vid.get('id')}"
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
                                safe_q = query.replace(" ", "_")
                                filename = f"{vid_id}_{safe_q}.mp4"
                                filepath = os.path.join(NATURE_IMAGES_DIR, filename)

                                logging.info(f"Found popular APOD-blended video ('{query}', {duration}s, ID: {vid_id}). Downloading...")
                                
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
                        vid_id = f"pixabay_vid_cosmic_{hit.get('id')}"
                        if vid_id in history:
                            continue

                        duration = hit.get("duration", 0)
                        if min_duration <= duration <= max_duration:
                            videos_data = hit.get("videos", {})
                            video_info = videos_data.get("large") or videos_data.get("medium") or videos_data.get("small")
                            
                            if video_info and video_info.get("url"):
                                download_url = video_info["url"]
                                safe_q = query.replace(" ", "_")
                                filename = f"{vid_id}_{safe_q}.mp4"
                                filepath = os.path.join(NATURE_IMAGES_DIR, filename)

                                logging.info(f"Found popular Pixabay video ('{query}', {duration}s, ID: {vid_id}). Downloading...")
                                
                                if _download_stream_to(filepath, download_url):
                                    history.add(vid_id)
                                    _save_video_history(history_file, history)
                                    return filepath

                except Exception as e:
                    logging.warning(f"Pixabay video fetch attempt for query '{query}' failed: {e}")

    logging.error(f"Failed to find any new popular APOD-aligned videos matching duration criteria ({min_duration}s–{max_duration}s).")
    return None
# =========================================================================

def fetch_pexels_video(query="nature", per_page=15):
    if not PEXELS_API_KEY:
        logging.info("PEXELS_API_KEY not set; skipping Pexels fetch.")
        return None
    search_url = "https://api.pexels.com/videos/search"
    headers = {"Authorization": PEXELS_API_KEY}
    params = {"query": query, "per_page": per_page, "page": 1}
    try:
        resp = requests.get(search_url, headers=headers, params=params, timeout=12)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logging.warning(f"Pexels search failed: {e}")
        return None

    videos = data.get("videos", [])
    if not videos:
        logging.info("Pexels search returned no videos.")
        return None

    random.shuffle(videos)
    for choice in videos:
        video_files = choice.get("video_files", [])
        if not video_files:
            continue

        file_url = None
        for vf in video_files:
            quality = vf.get("quality")
            q = quality.lower() if isinstance(quality, str) else ""

            if q in ("sd", "sd720", "sd_720", "small") and vf.get("link"):
                file_url = vf["link"]
                break
        if not file_url:
            candidates = [vf.get("link") for vf in video_files if vf.get("link")]
            if candidates:
                file_url = random.choice(candidates)

        if not file_url:
            continue

        logging.info(f"Pexels: trying to download {file_url} for query='{query}'")
        try:
            if os.path.exists(EXPECTED_VIDEO):
                os.remove(EXPECTED_VIDEO)
        except Exception:
            pass
        success = _download_stream_to(EXPECTED_VIDEO, file_url, headers=headers)
        if success and os.path.exists(EXPECTED_VIDEO):
            return EXPECTED_VIDEO
    return None

def fetch_pixabay_video(query="nature", per_page=20):
    if not PIXABAY_API_KEY:
        logging.info("PIXABAY_API_KEY not set; skipping Pixabay fetch.")
        return None
    url = "https://pixabay.com/api/videos/"
    params = {"key": PIXABAY_API_KEY, "q": query, "per_page": per_page}
    try:
        resp = requests.get(url, params=params, timeout=12)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logging.warning(f"Pixabay search failed: {e}")
        return None

    hits = data.get("hits", [])
    if not hits:
        logging.info("Pixabay returned no video hits.")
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

        logging.info(f"Pixabay: trying to download {file_url} for query='{query}'")
        try:
            if os.path.exists(EXPECTED_VIDEO):
                os.remove(EXPECTED_VIDEO)
        except Exception:
            pass
        success = _download_stream_to(EXPECTED_VIDEO, file_url)
        if success and os.path.exists(EXPECTED_VIDEO):
            return EXPECTED_VIDEO
    return None

def fetch_background_video_for_topic(topic):
    logging.info(f"Attempting to fetch fresh background video for topic: '{topic}'")
    path = fetch_pexels_video(query=topic)
    if path:
        logging.info("Fetched background from Pexels.")
        return path
    path = fetch_pixabay_video(query=topic)
    if path:
        logging.info("Fetched background from Pixabay.")
        return path
    logging.warning(f"Could not fetch background from Pexels or Pixabay for topic '{topic}'.")
    return None

def _create_silent_audio(duration_seconds, out_path="voiceover.mp3"):
    try:
        duration_seconds = max(0.5, float(duration_seconds))
    except Exception:
        duration_seconds = 4.0

    try:
        ms = int(duration_seconds * 1000)
        silent = AudioSegment.silent(duration=ms)
        silent.export(out_path, format=os.path.splitext(out_path)[1].lstrip(".") or "mp3")
        return out_path
    except Exception as e:
        logging.warning(f"pydub silent export failed for {out_path}: {e}; falling back to WAV.")
        fallback_path = os.path.splitext(out_path)[0] + ".wav"
        try:
            return _write_silent_wav(duration_seconds, fallback_path)
        except Exception as e2:
            logging.error(f"WAV silent fallback failed for {fallback_path}: {e2}")
            return None

def get_audio_duration(audio_file):
    if not audio_file or not os.path.exists(audio_file):
        logging.warning(f"get_audio_duration: file not found: {audio_file}")
        return None

    if audio_file.lower().endswith(".wav"):
        try:
            with wave.open(audio_file, "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                if rate > 0:
                    return frames / float(rate)
        except Exception as e:
            logging.warning(f"Could not read WAV duration for {audio_file}: {e}")

    if FFMPEG_EXE and os.path.exists(audio_file):
        try:
            probe = subprocess.run(
                [FFMPEG_EXE, "-i", audio_file],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
            text = probe.stderr or ""
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
            if m:
                h = int(m.group(1))
                mi = int(m.group(2))
                s = float(m.group(3))
                return h * 3600 + mi * 60 + s
        except Exception as e:
            logging.warning(f"Could not probe audio duration for {audio_file}: {e}")

    try:
        audio = AudioSegment.from_file(audio_file)
        return len(audio) / 1000.0
    except Exception as e:
        logging.warning(f"Could not get audio duration for {audio_file}: {e}")
        return None


def fetch_voiceover_voicerss(
    quote: str,
    api_key: str,
    fallback_silent_duration: int = 4,
    max_retries: int = 3,
    retry_delay: float = 3.0,
) -> str:
    """Fetches voiceover for the given quote using VoiceRSS API with retry logic and timeout protection."""
    global voiceover_file, _voiceover_cached_quote

    # 1. Return cached file if quote matches and file exists
    if _voiceover_cached_quote == quote and voiceover_file and os.path.exists(voiceover_file):
        return voiceover_file

    # 2. Cleanup legacy/existing files
    for fn in ("voiceover.mp3", "voiceover.wav"):
        if os.path.exists(fn):
            try:
                os.remove(fn)
            except Exception:
                pass

    voiceover_file = None
    _voiceover_cached_quote = None

    # 3. Missing API key fallback
    if not api_key:
        logging.warning("VOICE_RSS_API_KEY not set; using silent fallback audio")
        voiceover_file = _create_silent_audio(fallback_silent_duration, out_path="voiceover.mp3")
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

    # 4. Retry loop with exponential backoff
    for attempt in range(1, max_retries + 1):
        try:
            logging.info(f"Fetching VoiceRSS audio (attempt {attempt}/{max_retries})...")
            response = requests.get(url, params=params, timeout=timeout_config)
            response.raise_for_status()

            # VoiceRSS returns plain-text API error messages (e.g. rate limits or bad keys)
            if response.content.startswith(b"ERROR:"):
                error_msg = response.content.decode("utf-8", errors="ignore")
                logging.error(f"VoiceRSS returned API error payload: {error_msg}")
                break

            ct = response.headers.get("Content-Type", "")
            if "audio" not in ct.lower() and not response.content.startswith(b"ID3"):
                logging.error("TTS returned non-audio content; falling back to silent audio")
                break

            if len(response.content) < 1000:
                logging.warning("TTS returned suspiciously small payload; using silent fallback")
                break

            with open("voiceover.mp3", "wb") as f:
                f.write(response.content)

            voiceover_file = "voiceover.mp3"
            _voiceover_cached_quote = quote
            logging.info("Downloaded voiceover.mp3 cleanly")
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
            logging.error(f"Error fetching voiceover: {e}; using silent fallback")
            break

    # 5. Fallback on error or exhausted retries
    voiceover_file = _create_silent_audio(fallback_silent_duration, out_path="voiceover.mp3")
    _voiceover_cached_quote = quote
    return voiceover_file
    
def trim_audio(audio_file, max_duration=30):
    if not audio_file or not os.path.exists(audio_file):
        logging.warning(f"trim_audio: missing input: {audio_file}")
        return None
    try:
        audio = AudioSegment.from_file(audio_file)
    except Exception as e:
        logging.warning(f"trim_audio: ffmpeg decode failed for {audio_file}: {e}")
        return _create_silent_audio(min(max_duration, 4), out_path="trimmed_silent.mp3")
    trimmed = audio[: int(max_duration * 1000)]
    out = "trimmed_" + os.path.basename(audio_file)
    try:
        trimmed.export(out, format="mp3")
        return out
    except Exception as e:
        logging.error(f"trim_audio export failed: {e}")
        return _create_silent_audio(min(max_duration, 4), out_path="trimmed_silent.mp3")

def loop_sound(audio_file, target_duration):
    if not audio_file or not os.path.exists(audio_file):
        logging.warning("loop_sound: input missing, creating silent filler")
        return _create_silent_audio(target_duration, out_path="looped_silent.mp3")
    try:
        audio = AudioSegment.from_file(audio_file)
    except Exception as e:
        logging.warning(f"loop_sound: failed to open {audio_file}: {e}")
        return _create_silent_audio(target_duration, out_path="looped_silent.mp3")
    original = len(audio) / 1000.0
    if original <= 0:
        return _create_silent_audio(target_duration, out_path="looped_silent.mp3")
    loops_needed = int(target_duration / original) + 1
    full = audio * loops_needed
    trimmed = full[: int(target_duration * 1000)]
    out = "looped_" + os.path.basename(audio_file).split('.')[0] + ".mp3"
    try:
        trimmed.export(out, format="mp3")
        return out
    except Exception as e:
        logging.error(f"loop_sound export failed: {e}")
        return _create_silent_audio(target_duration, out_path="looped_silent.mp3")

def pre_extract_frames(video_src, output_dir, src_fps=30, tgt_fps=30, max_frames=None):
    if not video_src or not os.path.exists(video_src):
        logging.warning(f"pre_extract_frames: video not found: {video_src}")
        return False
    if not FFMPEG_EXE:
        logging.warning("FFmpeg executable not configured; cannot pre-extract frames.")
        return False
    if os.path.exists(output_dir):
        shutil.rmtree(output_dir)
    os.makedirs(output_dir, exist_ok=True)
    pattern = os.path.join(output_dir, "frame%05d.png")
    cmd = [FFMPEG_EXE, "-y", "-hide_banner", "-loglevel", "error", "-i", video_src]
    if max_frames:
        cmd += ["-vf", f"fps={tgt_fps}", "-frames:v", str(max_frames), pattern]
    else:
        cmd += ["-vf", f"fps={tgt_fps}", pattern]
    logging.info(f"pre_extract_frames: running ffmpeg (fps={tgt_fps})...")
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return True
    except Exception as e:
        logging.error(f"ffmpeg extraction failed: {e}")
        return False

def extract_video_frames(video_file, fps=30):
    if not video_file or not os.path.exists(video_file):
        logging.warning(f"extract_video_frames: missing video: {video_file}")
        return []
    if not FFMPEG_EXE:
        logging.warning("FFmpeg executable not configured; cannot extract frames.")
        return []
    existing = sorted([os.path.join(FRAMES_DIR, f) for f in os.listdir(FRAMES_DIR) if f.lower().endswith(('.jpg', '.png'))])
    if existing:
        logging.info(f"Using pre-extracted {len(existing)} frames from {FRAMES_DIR}")
        return existing
    pattern = os.path.join(FRAMES_DIR, "frame%05d.jpg")
    # Only the frames that are used, at most 1920 px wide, as JPEG: far less to decode, write and read back than
    # every frame of the whole clip as full-size PNG.
    cmd = [FFMPEG_EXE, "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", video_file,
           "-frames:v", str(MAX_BG_FRAMES), "-vf", f"fps={fps},scale='min(1920,iw)':-2", "-q:v", "2", pattern]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    except Exception as e:
        logging.error(f"ffmpeg extraction failed: {e}")
        return []
    return sorted([os.path.join(FRAMES_DIR, f) for f in os.listdir(FRAMES_DIR) if f.lower().endswith(('.jpg', '.png'))])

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


def fetch_quote(max_attempts=3, timeout=10):
    """A validated quote: ZenQuotes, then DummyJSON, then the local pool. Never empty (it used to end as 'No quote found')."""
    global quote_data
    quote_data = get_valid_quote(FALLBACK_QUOTES, max_attempts=max_attempts, timeout=timeout)
    return quote_data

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


def fetch_voiceover(quote, api_key, fallback_silent_duration=4, max_retries=3, retry_delay=3.0):
    """edge-tts first; the original VoiceRSS voice (then silence) is the fallback."""
    global voiceover_file, _voiceover_cached_quote, VOICE_GAIN_DB
    if _voiceover_cached_quote == quote and voiceover_file and os.path.exists(voiceover_file):
        return voiceover_file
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
    return fetch_voiceover_voicerss(quote, api_key, fallback_silent_duration, max_retries, retry_delay)


def create_quote_mobjects(quote_text, quote_author, frame_width, frame_height):
    wrapped = "\n".join(textwrap.wrap(quote_text, width=QUOTE_WRAP_CHARS))
    q = Paragraph(wrapped, alignment="center", line_spacing=0.6, font_size=QUOTE_FONT_SIZE)
    q.set_color_by_gradient(WHITE, YELLOW)
    try:
        max_w = frame_width * 0.86
        max_h = frame_height * 0.58
        q.set_width(min(q.width, max_w))
        q.set_height(min(q.height, max_h))
    except Exception:
        pass
    a = Text(f"- {quote_author}", font_size=AUTHOR_FONT_SIZE)
    a.set_color(YELLOW)
    return q, a

class AnimatedQuoteWithBackground(_LockSafeScene):
    def construct(self):
        
        # 1. Run the new image fetcher right at the beginning of the scene
        # fetch_hd_nature_images(num_images=1)
        # fetch_hd_nature_images2(num_images=1)
        # fetch_nature_video()

        total_duration = 7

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
                    continue
                _remove_path_safe(os.path.join(dirpath, name))

        logging.info("Clearing previous background files & frames.")
        preserve_name = os.path.basename(EXPECTED_SOUND)
        _clear_media_dir(BG_VIDEOS_DIR, preserve_names=())
        _clear_media_dir(BG_SOUNDS_DIR, preserve_names=(preserve_name,))
        _clear_media_dir(FRAMES_DIR, preserve_names=())

        for tmp_name in ("pexels_bg.mp4", "pixabay_bg.mp4"):
            _remove_path_safe(os.path.join(BASE_DIR, tmp_name))

        quote_info = fetch_quote()
        raw = quote_info.get('quote') or pick_fallback_quote()['quote']
        display_q = f'"{raw}"'
        author = quote_info.get('author', 'Unknown')

        audio = fetch_voiceover(raw, voice_api_key)

        measured_voice_dur = None
        if audio and os.path.exists(audio):
            try:
                measured_voice_dur = get_audio_duration(audio)
                if measured_voice_dur is not None:
                    logging.info(f"Measured voiceover duration: {measured_voice_dur:.2f}s")
            except Exception as e:
                logging.warning(f"Could not measure voiceover duration: {e}")

        if measured_voice_dur and measured_voice_dur > 0:
            total_duration = float(measured_voice_dur) + 0.25
            if total_duration > 120:
                total_duration = 120.0
            logging.info(f"Scene total_duration set from voiceover: {total_duration:.2f}s")

        # make room for the CTA: 0.8 + 2 + 1 + 0.8 + 0.8 (original animations) + CTA fade-in + hold
        total_duration = max(total_duration, 0.8 + 2 + 1 + 0.8 + 0.8 + CTA_TIME + CTA_HOLD)

        # random track from the "music" folder, else the original subclip.ogg
        bed_sound = pick_music() or (EXPECTED_SOUND if os.path.isfile(EXPECTED_SOUND) else None)
        if bed_sound:
            try:
                looped_effect = loop_sound(bed_sound, total_duration)
                if looped_effect and os.path.exists(looped_effect):
                    self.add_sound(looped_effect, gain=-10)
            except Exception as e:
                logging.warning(f"Background sound loading failed: {e}")

        env_topic = os.environ.get("BG_QUERY", None)
        chosen_topic = env_topic if env_topic else random.choice(TOPIC_CHOICES)
        logging.info(f"Topic finalized for video search: '{chosen_topic}'")

        fetched_video = fetch_background_video_for_topic(chosen_topic)
        video_background_file = fetched_video if (fetched_video and os.path.exists(fetched_video)) else EXPECTED_VIDEO

        if _fast_mode():
            # ffmpeg reads the video directly: no frame extraction, no per-frame background drawing in Manim
            self._qe_bg_video = video_background_file if os.path.exists(video_background_file) else None
            video_frames = []
        else:
            video_frames = extract_video_frames(video_background_file, fps=30)
        
        # --- FIXED PERFORMANCE: Lazy array lookup instead of 150+ pre-instantiated ImageMobjects ---
        if _fast_mode():
            pass    # ffmpeg draws the background
        elif not video_frames:
            logging.error("No background frames available. Scene will have no background.")
        else:
            # Load only the absolute first frame to start the container canvas
            bg_container = ImageMobject(video_frames[0]).scale_to_fit_width(config.frame_width)
            bg_container.set_z_index(-10)
            self.add(bg_container)

            # Limit framework pool length safely
            max_frames_pool = video_frames[:MAX_BG_FRAMES]

            # Updater: the background changes 15 times per second, but this runs on EVERY rendered frame (60/s).
            # So only read a frame when the index really changes, and swap the pixels inside the existing
            # ImageMobject instead of building (and copying) a new one each time.
            _last_idx = {"v": -1}

            def rapid_image_swap(mob, dt):
                swap_speed = 15
                index = int((self.time * swap_speed) % len(max_frames_pool))
                if index == _last_idx["v"]:
                    return
                _last_idx["v"] = index
                mob.pixel_array = np.array(Image.open(max_frames_pool[index]).convert("RGBA"))

            bg_container.add_updater(rapid_image_swap)

        q_mobj, a_mobj = create_quote_mobjects(display_q, author, self.camera.frame_width, self.camera.frame_height)
        q_mobj.move_to(UP * 0.5)
        a_mobj.next_to(q_mobj, DOWN, buff=0.4)
        cta_mobj = create_cta_mobject(self.camera.frame_width)

        if audio and os.path.exists(audio):
            try:
                voice_len = get_audio_duration(audio)
            except Exception:
                voice_len = None
            if voice_len and voice_len > total_duration + 0.001:
                trimmed = trim_audio(audio, max_duration=total_duration)
                if trimmed and os.path.exists(trimmed):
                    self.add_sound(trimmed, gain=VOICE_GAIN_DB)
            else:
                self.add_sound(audio, gain=VOICE_GAIN_DB)

        time_fadein = 0.8
        time_write = 2
        time_color = 1
        time_scale = 0.8
        time_author = 0.8

        self.play(FadeIn(q_mobj, shift=UP, scale=1.2), run_time=time_fadein)
        self.play(Write(q_mobj), run_time=time_write)
        self.play(q_mobj.animate.set_color_by_gradient(BLUE, PURPLE), run_time=time_color)
        self.play(q_mobj.animate.scale(1.1), run_time=time_scale)
        self.play(FadeIn(a_mobj, shift=UP), run_time=time_author)
        self.play(FadeIn(cta_mobj, shift=UP), run_time=CTA_TIME)

        time_used = time_fadein + time_write + time_color + time_scale + time_author + CTA_TIME
        remaining_time = total_duration - time_used

        if remaining_time > 1e-6:
            self.wait(remaining_time)

if __name__ == '__main__':
    if os.environ.get("AUTO_PREEXTRACT", "0") in ("1", "true", "yes"):
        if os.path.exists(EXPECTED_VIDEO):
            pre_extract_frames(EXPECTED_VIDEO, FRAMES_DIR, src_fps=30, tgt_fps=30, max_frames=600)