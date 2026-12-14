#!/usr/bin/env python3
"""
FrameVMax Auto 9:16 Viral Anime Phonk Short Builder (V2.1 Pro + Auto NCS Mood Matcher)
======================================================================================
Builds a CapCut-Pro-grade 9:16 (1080x1920, 60fps) anime hype Short directly from an episode MKV:
1. Single-Scene AI Director (Groq/Gemini) locks onto the ONE biggest fight/hype climax sequence
   in the episode AND selects the exact matching NCS Phonk mood (`dark_god`, `royalty_villain`,
   `hero_comeback`, `rage_fight`, `speed_combat`) with COMPLETE punchy kinetic lines.
2. Auto NCS Track Fetcher (`yt-dlp` via SoundCloud + official NCS YouTube fallback) automatically
   downloads the exact mood-matched 100% YPP-safe NCS Phonk track (no manual ncs_tracks/ upload needed!).
3. Sustained-Motion Sakuga Filter (`scdet` + `metadata=mode=print`) rejects static talking shots,
   landscape pans, and white fades by measuring sustained median frame-to-frame motion.
4. Pro AMV Effects:
   - Animated CapCut Pop-In Bounce + Micro-Shake Montserrat ExtraBold glow/stroke kinetic text
   - 3-Phase Montage Velocity Speed-Ramp (1.6x Impact Burst -> 0.62x Slow-Mo Hero Flex -> 1.45x Whip-Out)
   - Beat-synced rapid sakuga cuts (6 cuts) with White Flash (0.12s) + Damped Shake + RGB Chromatic Split
   - 1s pre-drop silence + Whoosh/Riser + Sub-Bass Boom SFX + Dark Cinema CC + 60fps output.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import urllib.request
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from extract_episode_clips import extract_eng_srt, fmt_ts, get_duration, run_cmd


GLOW_PALETTE: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    "white": ((255, 255, 255), (225, 240, 255)),
    "cyan": ((125, 235, 255), (0, 195, 255)),
    "purple": ((225, 165, 255), (175, 55, 255)),
    "red": ((255, 72, 72), (255, 20, 35)),
    "gold": ((255, 218, 79), (255, 175, 0)),
}

# Curated 100% YPP-Safe Official NCS Phonk Catalog matched by scene mood
NCS_MOOD_CATALOG: dict[str, dict[str, str]] = {
    "dark_god": {
        "name": "1$K1 - GODSLAYER [NCS Release]",
        "slug": "godslayer",
        "sc_query": "scsearch1:1$K1 GODSLAYER NCS",
        "yt_url": "https://www.youtube.com/watch?v=y5t4xLe3OmE",
        "credit": "Song: 1$K1 - GODSLAYER [NCS Release] | Music provided by NoCopyrightSounds | https://ncs.io/godslayer",
        "keywords": "god,demon,boss,transform,golden,final form,destroy,death,dark,almighty,power,overpower,monster",
    },
    "royalty_villain": {
        "name": "LXNGVX, Maestro Chives - Royalty Funk [NCS Release]",
        "slug": "royaltyfunk",
        "sc_query": "scsearch1:LXNGVX Maestro Chives Royalty Funk NCS",
        "yt_url": "https://www.youtube.com/watch?v=xoGDXTRJ6Ew",
        "credit": "Song: LXNGVX, Maestro Chives - Royalty Funk [NCS Release] | Music provided by NoCopyrightSounds | https://ncs.io/royaltyfunk",
        "keywords": "king,queen,royalty,bow,kneel,begone,fool,pathetic,cold,aura,throne,emperor,villain,magic",
    },
    "hero_comeback": {
        "name": "DR MØB, Chris Linton - Fearless Funk [NCS Release]",
        "slug": "fearlessfunk",
        "sc_query": "scsearch1:DR MOB Chris Linton Fearless Funk NCS",
        "yt_url": "https://www.youtube.com/watch?v=ngeEIRN-TRU",
        "credit": "Song: DR MØB, Chris Linton - Fearless Funk [NCS Release] | Music provided by NoCopyrightSounds | https://ncs.io/FearlessFunk",
        "keywords": "fearless,protect,never give up,stand up,limit,surpass,awaken,hero,comeback,believe,win",
    },
    "rage_fight": {
        "name": "ANGELPLAYA - PULL UP [NCS Release]",
        "slug": "pullup",
        "sc_query": "scsearch1:ANGELPLAYA PULL UP NCS",
        "yt_url": "https://www.youtube.com/watch?v=aQmeIePES6g",
        "credit": "Song: ANGELPLAYA - PULL UP [NCS Release] | Music provided by NoCopyrightSounds | https://ncs.io/pullup",
        "keywords": "rage,angry,kill,die,crush,blood,bastard,burn,hell,revenge,punch,smash,berserk",
    },
    "speed_combat": {
        "name": "RAIZHELL - Faster [NCS Release]",
        "slug": "faster",
        "sc_query": "scsearch1:RAIZHELL Faster NCS",
        "yt_url": "https://www.youtube.com/watch?v=ywwTbMd_scc",
        "credit": "Song: RAIZHELL - Faster [NCS Release] | Music provided by NoCopyrightSounds | https://ncs.io/faster",
        "keywords": "fast,speed,sword,blade,slash,flash,dodge,strike,lightning,duel,attack,fight",
    },
}

HYPE_KEYWORDS = (
    "die", "kill", "power", "attack", "fight", "strong", "destroy", "monster",
    "blood", "sword", "magic", "final", "enough", "begone", "fool", "crush",
    "finish", "god", "king", "limit", "form", "true", "hell", "burn",
    "impossible", "insane", "what the", "no way", "stop", "run", "awaken",
)


def ensure_montserrat_font(cache_dir: str) -> str:
    os.makedirs(cache_dir, exist_ok=True)
    target = os.path.join(cache_dir, "Montserrat-ExtraBold.ttf")
    if os.path.exists(target) and os.path.getsize(target) > 20000:
        return target
    urls = [
        "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-ExtraBold.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/montserrat/static/Montserrat-ExtraBold.ttf",
    ]
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "FrameVMax/2.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
            if len(data) > 20000:
                with open(target, "wb") as f:
                    f.write(data)
                return target
        except Exception:
            continue
    for fb in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ):
        if os.path.exists(fb):
            return fb
    return ""


def infer_mood_from_text(text: str, theme: str = "") -> str:
    """Match scene dialogue & theme to the best NCS Phonk mood."""
    blob = f"{text} {theme}".lower()
    best_mood = "dark_god"
    best_hits = -1
    for mood, meta in NCS_MOOD_CATALOG.items():
        kws = [k.strip() for k in meta["keywords"].split(",") if k.strip()]
        hits = sum(1 for kw in kws if kw in blob)
        if hits > best_hits:
            best_hits = hits
            best_mood = mood
    return best_mood


def pick_local_ncs_track(ncs_dir: str, requested_name: str = "", mood: str = "") -> str:
    """Check if a matching track already exists locally in ncs_tracks/."""
    if not ncs_dir or not os.path.isdir(ncs_dir):
        return ""
    exts = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
    tracks = sorted(
        os.path.join(ncs_dir, f)
        for f in os.listdir(ncs_dir)
        if f.lower().endswith(exts) and os.path.isfile(os.path.join(ncs_dir, f))
    )
    if not tracks:
        return ""
    req = (requested_name or "").strip().lower()
    if req:
        for t in tracks:
            if req in os.path.basename(t).lower():
                return t
    if mood in NCS_MOOD_CATALOG:
        slug = NCS_MOOD_CATALOG[mood]["slug"]
        for t in tracks:
            if slug in re.sub(r"[^a-z0-9]", "", os.path.basename(t).lower()):
                return t
    return random.choice(tracks)


def auto_fetch_ncs_track(
    mood: str,
    cache_dir: str,
    requested_name: str = "",
) -> tuple[str, str, str]:
    """
    Automatically download the exact mood-matched official NCS Phonk track via yt-dlp
    (SoundCloud first for zero datacenter blocks, then official NCS YouTube URL).
    Returns (audio_path, track_label, credit_text).
    """
    os.makedirs(cache_dir, exist_ok=True)

    # Order catalog: exact requested_name match first, then mood match, then remaining NCS Phonk tracks
    ordered_keys: list[str] = []
    req = (requested_name or "").strip().lower()
    if req:
        for k, meta in NCS_MOOD_CATALOG.items():
            if req in meta["name"].lower() or req in meta["slug"]:
                ordered_keys.append(k)
    if mood in NCS_MOOD_CATALOG and mood not in ordered_keys:
        ordered_keys.append(mood)
    for k in NCS_MOOD_CATALOG:
        if k not in ordered_keys:
            ordered_keys.append(k)

    yt_dlp_bin = shutil.which("yt-dlp") or ""
    if not yt_dlp_bin:
        print("[AUDIO] yt-dlp not found; cannot auto-download NCS track.")
        return "", "", ""

    for key in ordered_keys:
        meta = NCS_MOOD_CATALOG[key]
        out_tpl = os.path.join(cache_dir, f"ncs_{meta['slug']}.%(ext)s")
        # Try SoundCloud search first (super reliable on GitHub Actions), then official NCS YouTube
        sources = [
            ("SoundCloud", [meta["sc_query"]]),
            ("YouTube-Android", ["--extractor-args", "youtube:player_client=android,web", meta["yt_url"]]),
        ]
        for src_name, src_args in sources:
            try:
                cmd = [
                    yt_dlp_bin,
                    "--no-playlist",
                    "-x", "--audio-format", "mp3", "--audio-quality", "192K",
                    "--max-filesize", "20M",
                    "--socket-timeout", "20",
                    "-o", out_tpl,
                    *src_args,
                ]
                res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=65)
                expected_mp3 = os.path.join(cache_dir, f"ncs_{meta['slug']}.mp3")
                if res.returncode == 0 and os.path.exists(expected_mp3) and os.path.getsize(expected_mp3) > 80000:
                    print(f"[AUDIO] Auto-fetched mood-matched NCS track via {src_name}: {meta['name']}")
                    return expected_mp3, meta["name"], meta["credit"]
            except Exception as exc:
                print(f"[AUDIO] {src_name} fetch failed for {meta['slug']}: {exc}")

    return "", "", ""


def detect_mega_drop_and_beats(
    audio_path: str,
    min_drop: float = 13.5,
    max_drop: float = 24.5,
    num_drop_cuts: int = 6,
) -> tuple[float, list[float]]:
    """
    Detect the biggest low-frequency bass drop surge AND return beat-synced durations
    for the drop clips (snapped to every 4 beats ~ 1.7s-2.4s per cut).
    """
    default_durs = [2.2] * num_drop_cuts
    try:
        import librosa
        import numpy as np

        y, sr = librosa.load(audio_path, sr=22050, duration=max_drop + 20.0, mono=True)
        if y.size == 0:
            return 19.5, default_durs

        stft = np.abs(librosa.stft(y, n_fft=2048, hop_length=512))
        freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
        bass = stft[freqs <= 160.0, :].mean(axis=0)
        times = librosa.frames_to_time(np.arange(len(bass)), sr=sr, hop_length=512)

        win_frames = max(4, int(1.5 * sr / 512))
        scores = np.zeros_like(bass)
        for idx in range(win_frames, len(bass) - win_frames):
            t = times[idx]
            if min_drop <= t <= max_drop:
                before = float(bass[idx - win_frames : idx].mean())
                after = float(bass[idx : idx + win_frames].mean())
                scores[idx] = (after - before * 0.85) * 1.6 + after * 0.4
        best_idx = int(np.argmax(scores))
        drop_sec = float(times[best_idx]) if scores[best_idx] > 0 else 19.5

        tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="frames")
        beat_t = librosa.frames_to_time(beats, sr=sr)
        if len(beat_t) > 0:
            nearest = float(beat_t[int(np.argmin(np.abs(beat_t - drop_sec)))])
            if abs(nearest - drop_sec) <= 0.22:
                drop_sec = nearest

        post_beats = [float(b) for b in beat_t if b > drop_sec + 0.1]
        cut_durs: list[float] = []
        cur_t = drop_sec
        for _ in range(num_drop_cuts):
            target = cur_t + 2.05
            cands = [b for b in post_beats if cur_t + 1.55 <= b <= cur_t + 2.55]
            if cands:
                nxt = min(cands, key=lambda b: abs(b - target))
                cut_durs.append(round(nxt - cur_t, 3))
                cur_t = nxt
            else:
                bpm_val = float(tempo[0]) if hasattr(tempo, "__len__") else float(tempo or 132.0)
                bar = round(4.0 * 60.0 / max(95.0, min(170.0, bpm_val)), 3)
                cut_durs.append(max(1.65, min(2.45, bar)))
                cur_t += cut_durs[-1]

        print(f"[AUDIO] Mega drop at {drop_sec:.2f}s | Beat-synced cuts: {cut_durs} ({os.path.basename(audio_path)})")
        return round(drop_sec, 2), cut_durs
    except Exception as exc:
        print(f"[AUDIO] Drop detection fallback ({exc}) -> 19.5s")
        return 19.5, default_durs


def detect_mega_drop(audio_path: str, min_drop: float = 13.5, max_drop: float = 24.5) -> float:
    drop_sec, _ = detect_mega_drop_and_beats(audio_path, min_drop=min_drop, max_drop=max_drop)
    return drop_sec


def synthesize_sfx_wav(kind: str, out_wav: str, duration: float = 1.0) -> str:
    """Synthesize clean Whoosh/Riser or Sub-Bass Boom SFX as stereo 48kHz WAV."""
    sr = 48000
    n = int(sr * duration)
    buf = bytearray()
    seed = 1337
    for i in range(n):
        t = i / sr
        p = t / max(0.001, duration)
        seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
        noise = (seed / 1073741824.0) - 1.0
        if kind in ("riser", "whoosh"):
            freq = 130.0 + 1050.0 * (p ** 2.2)
            tone = math.sin(2.0 * math.pi * freq * t) * 0.36
            whoosh = noise * (p ** 2.3) * 0.52
            env = math.sin(math.pi * min(1.0, p * 0.96)) * (0.22 + 0.78 * p)
            s = math.tanh((tone + whoosh) * env * 1.45) * 0.82
        else:  # boom
            freq = 42.0 + 145.0 * math.exp(-t * 19.0)
            sub = math.sin(2.0 * math.pi * freq * t) * math.exp(-t * 4.0)
            punch = noise * math.exp(-t * 34.0) * 0.60
            s = math.tanh((sub * 1.9 + punch) * 1.35) * 0.94
        val = int(max(-0.98, min(0.98, s)) * 32767)
        buf.extend(struct.pack("<hh", val, val))
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))
    return out_wav


def synthesize_fallback_phonk(out_wav: str, duration: float, drop_sec: float) -> str:
    """Emergency fallback dark phonk beat only if both ncs_tracks/ AND network auto-fetch fail."""
    sr = 48000
    n = int(sr * (duration + 1.0))
    bpm = 138.0
    beat = 60.0 / bpm
    riff = [1.0, 1.0, 1.189, 1.498, 1.335, 1.189, 1.0, 0.891]
    buf = bytearray()
    seed = 4242
    for i in range(n):
        t = i / sr
        in_drop = t >= drop_sec
        step_idx = int((t / beat) * 2)
        step_t = ((t / beat) * 2 - step_idx) * (beat / 2.0)
        kt = t % (beat * (0.5 if in_drop else 1.0))
        kfreq = 52.0 * (1.0 + 3.0 * math.exp(-kt * 28.0))
        kick = math.tanh(math.sin(2.0 * math.pi * kfreq * kt) * math.exp(-kt * 6.0) * (2.6 if in_drop else 1.5)) * (0.62 if in_drop else 0.40)
        cb = 523.25 * riff[step_idx % len(riff)]
        lead = (math.sin(2.0 * math.pi * cb * t) * 0.65 + math.sin(2.0 * math.pi * cb * 1.48 * t) * 0.35) * math.exp(-step_t * 15.0) * (0.34 if in_drop else 0.22)
        seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
        noise = (seed / 1073741824.0) - 1.0
        ht = t % (beat / 4.0)
        hat = noise * math.exp(-ht * 55.0) * (0.14 if in_drop else 0.07)
        s = math.tanh((kick + lead + hat) * 1.1) * 0.90
        val = int(max(-0.96, min(0.96, s)) * 32767)
        buf.extend(struct.pack("<hh", val, val))
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))
    return out_wav


def score_motion_window(mkv: str, start_sec: float, dur: float = 2.6) -> float:
    """
    Measure SUSTAINED sakuga animation motion via `scdet` + `metadata=mode=print`:
    - Discards the top-2 spike frames so a single scene cut or fade-to-white can't fake high motion
    - Rewards sustained multi-frame action bursts and strictly penalizes static talking/landscapes.
    """
    try:
        res = subprocess.run(
            [
                "ffmpeg", "-v", "info",
                "-ss", f"{start_sec:.2f}", "-t", f"{dur:.2f}",
                "-i", mkv,
                "-vf", "scale=160:-2,fps=8,scdet=t=100,metadata=mode=print",
                "-an", "-f", "null", "-",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=25,
        )
        scores = [float(m) for m in re.findall(r"lavfi\.scd\.mafd[=:]\s*([0-9.]+)", res.stderr or "")]
        scores = [s for s in scores[1:] if s >= 0.0]
        if len(scores) < 4:
            return 0.0
        trimmed = sorted(scores)[:-2] if len(scores) > 5 else sorted(scores)
        med = statistics.median(trimmed)
        active_ratio = sum(1 for s in trimmed if s >= 3.0) / max(1, len(trimmed))
        if active_ratio < 0.30:
            return round(med * 0.35, 3)
        return round(med * (0.75 + active_ratio), 3)
    except Exception:
        return 0.0


def clean_complete_punchline(raw_text: str, max_words: int = 9) -> str:
    """Keep COMPLETE, natural sentences (up to 9 words) — NEVER chop a sentence mid-thought!"""
    txt = re.sub(r"\s+", " ", (raw_text or "").strip())
    txt = re.sub(r"^[—–\-.\s]+", "", txt)
    if not txt:
        return ""
    clauses = [c.strip() for c in re.split(r"(?<=[.!?])\s+", txt) if c.strip()]
    for cl in clauses:
        if 1 <= len(cl.split()) <= max_words:
            if "!" in cl or "?" in cl:
                return cl.upper()
    for cl in clauses:
        if 1 <= len(cl.split()) <= max_words:
            return cl.upper()
    sub = [c.strip(" ,;:") for c in re.split(r"[,;:]\s+", txt) if c.strip()]
    for cl in sub:
        if 2 <= len(cl.split()) <= max_words:
            return cl.upper()
    words = txt.split()[:max_words]
    dangling = {"to", "in", "at", "of", "the", "a", "an", "for", "with", "on", "by", "and", "or", "but", "is", "are", "can", "will"}
    while len(words) > 2 and words[-1].lower().strip(".,!?") in dangling:
        words.pop()
    return " ".join(words).upper().strip()


def ai_direct_short_plan(
    cues: list[dict],
    theme: str,
    safe_start: float,
    safe_end: float,
) -> dict:
    """
    Single-Scene AI Director (Groq/Gemini):
    Locks onto the SINGLE biggest fight / power-up / hype climax sequence in the episode
    AND selects the best matching NCS Phonk mood (`music_mood`).
    """
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if (not groq_key and not gemini_key) or not cues:
        return {}

    safe_cues = [c for c in cues if safe_start <= c["start"] <= safe_end]
    step = max(1, len(safe_cues) // 260)
    transcript = "\n".join(f"[{c['start']:.1f}s] {c['text']}" for c in safe_cues[::step][:260])

    prompt = f"""You are an elite viral anime YouTube Shorts / TikTok AMV director (UNIQUE. / Dark Phonk style).

USER THEME: "{theme}"

CRITICAL STORY COHERENCE RULE:
First, scan the transcript and identify the SINGLE MOST INTENSE FIGHT, TRANSFORMATION, OR BADASS CLIMAX SCENE in the episode (a continuous 2-to-6-minute scene window).
DO NOT mix unrelated scenes from different parts of the episode! NEVER pick news reports, computer typing, romance/crying epilogues, or casual slice-of-life chatter.

From THAT SINGLE FIGHT/CLIMAX SCENE ONLY, design a tight 32-second viral AMV Short:
1. "music_mood": Pick the EXACT matching NCS Phonk mood for this scene from:
   - "dark_god" (GODSLAYER — boss reveal, godlike transformation, overpowering terror)
   - "royalty_villain" (Royalty Funk — cold villain aura, royal flex, badass magic dominance)
   - "hero_comeback" (Fearless Funk — epic hero awakening, surpassing limits, comeback)
   - "rage_fight" (PULL UP — raw anger, berserk brawl, brutal revenge fight)
   - "speed_combat" (Faster — fast sword/lightning/martial-arts duel)
2. "scene_window": [start_sec, end_sec] of that single main fight/hype scene.
3. "buildup": Exactly 4 escalating dialogue clips in STRICT CHRONOLOGICAL ORDER (t1 < t2 < t3 < t4) from that same scene leading into the drop:
   - Clips 1-3: Rising threat, tension, shock, or power-up lines (each 3.5s-5.0s).
   - Clip 4 (FINAL PRE-DROP CLIMAX): The single hardest 1-4 word badass punchline or reveal right before the fight explodes!
   - CRITICAL TEXT RULE: Every "display_text" MUST be a COMPLETE, GRAMMATICALLY FINISHED 2-6 word punchline in ALL CAPS! NEVER cut off a sentence mid-thought.
   - Pick "color" from ["white", "cyan", "purple", "red", "gold"] (make Clip 4 "gold" or "red").
4. "drop_candidates": 10 timestamps (seconds) strictly INSIDE the high-action combat/explosion/transformation moments of THAT SAME FIGHT SCENE (between {int(safe_start)}s and {int(safe_end)}s, at least 5s apart). Strictly AVOID static talking heads, landscapes, sunsets, moons, or emotional hugging/crying!

Return ONLY valid JSON (no markdown fences):
{{
  "title_hook": "SHORT 2-3 WORD HOOK TITLE",
  "music_mood": "dark_god",
  "scene_window": [450.0, 920.0],
  "buildup": [
    {{"start_sec": 462.0, "duration_sec": 4.2, "display_text": "YOU AREN'T BLUFFING.", "color": "cyan"}},
    {{"start_sec": 488.0, "duration_sec": 4.2, "display_text": "THAT POWER IS INSANE!", "color": "white"}},
    {{"start_sec": 521.0, "duration_sec": 4.8, "display_text": "BLOW YOU TO PIECES.", "color": "red"}},
    {{"start_sec": 544.0, "duration_sec": 5.2, "display_text": "GOLDEN FRIEZA.", "color": "gold"}}
  ],
  "drop_candidates": [552.0, 568.0, 594.0, 622.0, 655.0, 688.0, 715.0, 748.0, 790.0, 825.0]
}}

TRANSCRIPT:
{transcript}"""

    def _parse(raw: str) -> dict:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not m:
            return {}
        obj = json.loads(m.group(0))
        if isinstance(obj, dict) and isinstance(obj.get("buildup"), list) and len(obj["buildup"]) >= 3:
            return obj
        return {}

    if groq_key:
        for model in ("llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
            try:
                body = json.dumps({
                    "model": model,
                    "temperature": 0.30,
                    "messages": [
                        {"role": "system", "content": "Return ONLY a valid JSON object."},
                        {"role": "user", "content": prompt},
                    ],
                }).encode("utf-8")
                req = urllib.request.Request(
                    "https://api.groq.com/openai/v1/chat/completions",
                    data=body,
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json", "User-Agent": "FrameVMax/2.0"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parsed = _parse(data["choices"][0]["message"]["content"])
                if parsed:
                    print(f"[AI DIRECTOR] Single-scene storytelling plan via Groq ({model}) | mood={parsed.get('music_mood')}")
                    return parsed
            except Exception as exc:
                print(f"[WARN] Groq Short Director failed ({model}): {exc}")

    if gemini_key:
        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
                body = json.dumps({
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.30, "responseMimeType": "application/json"},
                }).encode("utf-8")
                req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parsed = _parse(data["candidates"][0]["content"]["parts"][0]["text"])
                if parsed:
                    print(f"[AI DIRECTOR] Single-scene storytelling plan via Gemini ({model}) | mood={parsed.get('music_mood')}")
                    return parsed
            except Exception as exc:
                print(f"[WARN] Gemini Short Director failed ({model}): {exc}")

    return {}


def build_offline_single_scene_plan(
    cues: list[dict],
    safe_start: float,
    safe_end: float,
    theme: str = "",
) -> dict:
    """Smart offline fallback locking onto the SINGLE densest 3.5-minute fight/hype cluster."""
    safe_cues = [c for c in cues if safe_start <= c["start"] <= safe_end]
    if not safe_cues:
        return {}

    def _cue_hype(c: dict) -> float:
        t = c["text"].lower()
        sc = 0.0
        if "!" in t:
            sc += 2.5
        if "?" in t:
            sc += 1.0
        for kw in HYPE_KEYWORDS:
            if kw in t:
                sc += 2.0
        if len(t.split()) <= 8:
            sc += 0.8
        return sc

    best_win = (safe_start, min(safe_end, safe_start + 210.0))
    best_score = -1.0
    win_len = 210.0
    t_cur = safe_start
    while t_cur + 60.0 <= safe_end:
        w_end = min(safe_end, t_cur + win_len)
        w_cues = [c for c in safe_cues if t_cur <= c["start"] <= w_end]
        sc = sum(_cue_hype(c) for c in w_cues)
        if sc > best_score and len(w_cues) >= 4:
            best_score = sc
            best_win = (t_cur, w_end)
        t_cur += 25.0

    w_start, w_end = best_win
    cluster = [c for c in safe_cues if w_start <= c["start"] <= w_end]
    ranked = sorted(cluster, key=_cue_hype, reverse=True)

    chosen: list[dict] = []
    for c in ranked:
        if all(abs(c["start"] - p["start"]) >= 8.0 for p in chosen):
            chosen.append(c)
        if len(chosen) >= 4:
            break
    if len(chosen) < 4:
        step = max(1, len(cluster) // 4)
        chosen = cluster[::step][:4]
    chosen.sort(key=lambda c: c["start"])

    colors = ["cyan", "white", "red", "gold"]
    buildup = [
        {
            "start_sec": max(safe_start, c["start"] - 0.4),
            "duration_sec": 4.5,
            "display_text": clean_complete_punchline(c["text"], max_words=9),
            "color": colors[i % len(colors)],
        }
        for i, c in enumerate(chosen)
    ]

    d_start = max(safe_start, w_start)
    d_end = min(safe_end - 4.0, max(w_end + 60.0, d_start + 120.0))
    span = max(8.0, (d_end - d_start) / 10.0)
    drop_cands = [round(d_start + i * span, 1) for i in range(10)]
    mood = infer_mood_from_text(" ".join(c["text"] for c in cluster), theme)
    print(f"[OFFLINE DIRECTOR] Locked onto single hype cluster {fmt_ts(w_start)}–{fmt_ts(w_end)} | mood={mood}")
    return {"scene_window": [w_start, w_end], "music_mood": mood, "buildup": buildup, "drop_candidates": drop_cands}


def render_kinetic_text_png(
    text: str,
    color_name: str,
    font_path: str,
    out_png: str,
    width: int = 1080,
    height: int = 1920,
    is_climax: bool = False,
) -> str:
    """Render bold Montserrat kinetic text with thick black stroke + dual-layer colored neon glow."""
    fill_rgb, glow_rgb = GLOW_PALETTE.get(color_name.lower(), GLOW_PALETTE["white"])
    label = re.sub(r"\s+", " ", (text or "").strip().upper())
    font_size = 132 if is_climax else 90
    stroke_w = 11 if is_climax else 8
    max_w = int(width * 0.86)

    def _load(sz: int):
        return ImageFont.truetype(font_path, sz) if font_path else ImageFont.load_default()

    dummy = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(dummy)
    font = _load(font_size)

    def _wrap(fnt) -> list[str]:
        words = label.split()
        if is_climax and len(words) == 2:
            return words
        lines: list[str] = []
        cur = ""
        for w in words:
            cand = f"{cur} {w}".strip()
            bb = ddraw.textbbox((0, 0), cand, font=fnt, stroke_width=stroke_w)
            if (bb[2] - bb[0]) <= max_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines[:3]

    lines = _wrap(font)
    while font_size > 48:
        if all(
            (ddraw.textbbox((0, 0), ln, font=font, stroke_width=stroke_w)[2]
             - ddraw.textbbox((0, 0), ln, font=font, stroke_width=stroke_w)[0]) <= max_w
            for ln in lines
        ):
            break
        font_size -= 6
        font = _load(font_size)
        lines = _wrap(font)

    line_gap = int(font_size * 1.14)
    total_h = line_gap * len(lines)
    y_center = int(height * (0.56 if is_climax else 0.50))
    start_y = y_center - total_h // 2

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    positions: list[tuple[int, int, str]] = []
    for idx, ln in enumerate(lines):
        bb = ddraw.textbbox((0, 0), ln, font=font, stroke_width=stroke_w)
        tw = bb[2] - bb[0]
        tx = (width - tw) // 2 - bb[0]
        ty = start_y + idx * line_gap - bb[1]
        positions.append((tx, ty, ln))
        gdraw.text((tx, ty), ln, font=font, fill=(*glow_rgb, 255), stroke_width=20, stroke_fill=(*glow_rgb, 255))

    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    canvas = Image.alpha_composite(canvas, glow.filter(ImageFilter.GaussianBlur(radius=34)))
    canvas = Image.alpha_composite(canvas, glow.filter(ImageFilter.GaussianBlur(radius=12)))

    fdraw = ImageDraw.Draw(canvas)
    for tx, ty, ln in positions:
        fdraw.text((tx + 6, ty + 8), ln, font=font, fill=(0, 0, 0, 230), stroke_width=stroke_w, stroke_fill=(0, 0, 0, 230))
        fdraw.text((tx, ty), ln, font=font, fill=(*fill_rgb, 255), stroke_width=stroke_w, stroke_fill=(5, 5, 10, 255))

    canvas.save(out_png, "PNG")
    return out_png


def render_animated_text_clip(
    png_path: str,
    out_mov: str,
    duration: float,
    is_climax: bool = False,
) -> str:
    """
    Crash-free 60fps RGBA CapCut Pop-In Bounce + Alpha Fade animation rendered via Pillow
    and piped to FFmpeg (1080x1920 fixed size, ~1.3s per clip, zero dynamic-scale segfaults).
    """
    fps = 60
    dur = max(0.5, float(duration))
    total_frames = max(12, int(round(dur * fps)))
    base = Image.open(png_path).convert("RGBA")
    W, H = base.size

    bbox = base.getbbox()
    if not bbox:
        bbox = (0, 0, W, H)
    patch = base.crop(bbox)
    pw, ph = patch.size
    cx = (bbox[0] + bbox[2]) / 2.0
    cy = (bbox[1] + bbox[3]) / 2.0

    def _make_frame(scale_f: float, alpha_f: float) -> bytes:
        nw = max(2, int(round(pw * scale_f)))
        nh = max(2, int(round(ph * scale_f)))
        resized = patch.resize((nw, nh), Image.Resampling.BILINEAR)
        if alpha_f < 0.999:
            r, g, b, a = resized.split()
            a = a.point(lambda p: int(p * alpha_f))
            resized = Image.merge("RGBA", (r, g, b, a))
        frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        px = int(round(cx - nw / 2.0))
        py = int(round(cy - nh / 2.0))
        frame.paste(resized, (px, py), resized)
        return frame.tobytes()

    hold_bytes = _make_frame(1.0, 1.0)
    pop_in_frames = 14 if is_climax else 12
    fade_out_frames = 6

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(fps),
            "-i", "-",
            "-c:v", "qtrle", "-pix_fmt", "argb",
            out_mov,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    try:
        for fi in range(total_frames):
            if fi < pop_in_frames:
                p = fi / max(1, pop_in_frames - 1)
                if p < 0.65:
                    sc = 0.70 + 0.38 * (p / 0.65)
                else:
                    sc = 1.08 - 0.08 * ((p - 0.65) / 0.35)
                al = min(1.0, (fi + 1) / 4.0)
                proc.stdin.write(_make_frame(sc, al))
            elif fi >= total_frames - fade_out_frames:
                rem = total_frames - 1 - fi
                al = max(0.0, rem / float(fade_out_frames))
                proc.stdin.write(_make_frame(1.0, al))
            else:
                proc.stdin.write(hold_bytes)
    finally:
        proc.stdin.close()
    err = proc.stderr.read() if proc.stderr else b""
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"Animated text encode failed: {err.decode('utf-8', 'ignore')[-400:]}")
    return out_mov


def render_velocity_drop_clip(
    mkv: str,
    start_sec: float,
    target_dur: float,
    out_mp4: str,
    dark_cc: str,
    heavy_hit: bool = True,
) -> str:
    """
    Render a CapCut-Pro Montage Velocity Drop Clip:
    - 3-phase speed ramp: Fast Impact Burst (1.6x) -> Smooth Slow-Mo Hero Flex (0.62x) -> Fast Whip-Out (1.45x)
    - White Flash (0.12s) + Zoom-Punch + Damped Impact Shake (0.40s) + RGB Chromatic Split hit on beat!
    """
    t_dur = max(1.4, float(target_dur))
    p1_out = min(0.38, t_dur * 0.20)
    p2_out = t_dur * 0.52
    p3_out = max(0.25, t_dur - p1_out - p2_out)

    s1 = p1_out * 1.60
    s2 = p2_out * 0.62
    s3 = p3_out * 1.45
    src_total = s1 + s2 + s3 + 0.15

    amp_x = 24 if heavy_hit else 14
    amp_y = 18 if heavy_hit else 10
    rgb_shift = 9 if heavy_hit else 5

    cam_motion = (
        f"scale=1240:2204:force_original_aspect_ratio=increase:flags=lanczos,crop=1240:2204,"
        f"crop=w='1080':h='1920':"
        f"x='(in_w-1080)/2 + {amp_x}*sin(t*62)*exp(-t*6.2)':"
        f"y='(in_h-1920)/2 + {amp_y}*cos(t*54)*exp(-t*6.2)'"
    )

    fc = (
        f"[0:v]trim=0:{s1:.3f},setpts=(PTS-STARTPTS)/1.60[v1];"
        f"[0:v]trim={s1:.3f}:{s1 + s2:.3f},setpts=(PTS-STARTPTS)/0.62[v2];"
        f"[0:v]trim={s1 + s2:.3f}:{s1 + s2 + s3:.3f},setpts=(PTS-STARTPTS)/1.45[v3];"
        f"[v1][v2][v3]concat=n=3:v=1:a=0,"
        f"{cam_motion},"
        f"rgbashift=rh={rgb_shift}:bh=-{rgb_shift}:enable='lt(t,0.22)',"
        f"{dark_cc},"
        f"fade=t=in:st=0:d=0.12:color=white,"
        f"fps=60,setsar=1[vout]"
    )

    run_cmd([
        "ffmpeg", "-y",
        "-ss", f"{start_sec:.2f}", "-t", f"{src_total:.2f}", "-i", mkv,
        "-f", "lavfi", "-t", f"{t_dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "1:a:0", "-sn",
        "-t", f"{t_dur:.3f}",
        "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", "60",
        "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
        out_mp4,
    ], capture=True)
    return out_mp4


def build_auto_short(
    mkv: str,
    out_mp4: str,
    theme: str,
    ncs_dir: str = "ncs_tracks",
    ncs_track_name: str = "",
) -> dict:
    """End-to-end V2.1 Pro 9:16 Viral Anime Phonk Short builder with Auto Mood-Matched NCS Music."""
    dur = get_duration(mkv)
    safe_start = min(110.0, max(10.0, dur * 0.08))
    safe_end = max(safe_start + 60.0, dur - min(110.0, dur * 0.08))

    work_dir = tempfile.mkdtemp(prefix="auto_short_v2_")
    try:
        srt_path = os.path.join(work_dir, "episode.srt")
        cues = extract_eng_srt(mkv, srt_path)
        font_path = ensure_montserrat_font(os.path.join(work_dir, "fonts"))

        # 1. Single-Scene AI Director plan FIRST so we know the exact mood of the fight scene!
        plan = ai_direct_short_plan(cues, theme, safe_start, safe_end)
        if not plan or len(plan.get("buildup") or []) < 3:
            plan = build_offline_single_scene_plan(cues, safe_start, safe_end, theme)

        buildup = (plan.get("buildup") or [])[:4]
        drop_cands = plan.get("drop_candidates") or []
        mood = str(plan.get("music_mood") or "").strip().lower()
        if mood not in NCS_MOOD_CATALOG:
            mood = infer_mood_from_text(" ".join(str(b.get("display_text", "")) for b in buildup), theme)

        # 2. Auto-match & auto-fetch real 100% YPP-safe NCS Phonk track!
        num_drop_cuts = 6
        ncs_credit = ""
        ncs_path = pick_local_ncs_track(ncs_dir, ncs_track_name, mood=mood)
        if ncs_path:
            bgm_label = Path(ncs_path).stem
            ncs_credit = f"Music: {bgm_label} (NoCopyrightSounds)"
        else:
            ncs_path, bgm_label, ncs_credit = auto_fetch_ncs_track(
                mood=mood,
                cache_dir=os.path.join(work_dir, "ncs_cache"),
                requested_name=ncs_track_name,
            )

        if ncs_path and os.path.exists(ncs_path):
            drop_sec, drop_durs = detect_mega_drop_and_beats(
                ncs_path, min_drop=14.0, max_drop=23.5, num_drop_cuts=num_drop_cuts
            )
        else:
            drop_sec = 19.5
            drop_durs = [2.174] * num_drop_cuts
            ncs_path = synthesize_fallback_phonk(os.path.join(work_dir, "fallback_phonk.wav"), 38.0, drop_sec)
            bgm_label = "Original Dark Phonk Beat (Offline Fallback)"
            ncs_credit = "Original Dark Phonk Beat"

        for b in buildup:
            b["display_text"] = clean_complete_punchline(str(b.get("display_text") or ""), max_words=9)
        buildup.sort(key=lambda b: float(b.get("start_sec", 0.0)))

        if len(drop_cands) < 6:
            win = plan.get("scene_window") or [safe_start, safe_end]
            w0 = max(safe_start, float(win[0]))
            w1 = min(safe_end - 4.0, max(float(win[1]), w0 + 90.0))
            span = max(6.0, (w1 - w0) / 10.0)
            drop_cands = [round(w0 + i * span, 1) for i in range(10)]

        # 3. Sustained-Motion Sakuga Filter: strictly REJECT static shots, landscapes & white fades!
        print(f"[MOTION] Scanning {len(drop_cands)} drop candidates for sustained sakuga action...")
        scored_drops: list[tuple[float, float]] = []
        for ts in drop_cands:
            try:
                t = max(safe_start, min(safe_end - 4.0, float(ts)))
            except (TypeError, ValueError):
                continue
            sc = score_motion_window(mkv, t, dur=2.6)
            scored_drops.append((sc, t))
            print(f"  candidate {fmt_ts(t)} -> sustained_motion={sc:.2f}")
        scored_drops.sort(key=lambda x: x[0], reverse=True)

        chosen_drops: list[float] = []
        for _, t in scored_drops:
            if all(abs(t - prev) >= 5.0 for prev in chosen_drops):
                chosen_drops.append(t)
            if len(chosen_drops) >= num_drop_cuts:
                break
        chosen_drops.sort()
        drop_durs = drop_durs[: len(chosen_drops)]

        # 4. Fit build-up clip durations so Climax Clip ends EXACTLY at drop_sec!
        raw_sum = sum(max(2.5, float(b.get("duration_sec", 4.5))) for b in buildup)
        scale_f = drop_sec / max(1.0, raw_sum)
        for b in buildup:
            b["fit_dur"] = round(max(2.2, float(b.get("duration_sec", 4.5)) * scale_f), 3)
        diff = round(drop_sec - sum(b["fit_dur"] for b in buildup), 3)
        buildup[-1]["fit_dur"] = round(max(2.0, buildup[-1]["fit_dur"] + diff), 3)

        # 5. Dark Cinema Color Grading
        dark_cc = (
            "eq=contrast=1.26:saturation=1.24:brightness=-0.04,"
            "unsharp=5:5:0.9:5:5:0.0,vignette=PI/4.3"
        )
        seg_files: list[str] = []
        text_anim_specs: list[tuple[str, float, float, bool]] = []
        cursor = 0.0

        # Build-up clips: Japanese voice polish + smooth subtle drift + crisp dark-flash cut
        for idx, b in enumerate(buildup):
            st = max(0.0, min(dur - 3.0, float(b["start_sec"])))
            cdur = float(b["fit_dur"])
            is_climax = (idx == len(buildup) - 1)
            seg = os.path.join(work_dir, f"buildup_{idx:02d}.mp4")

            drift_crop = (
                f"scale=1136:2020:force_original_aspect_ratio=increase:flags=lanczos,crop=1136:2020,"
                f"crop=w=1080:h=1920:x='(in_w-1080)/2 + 16*sin(t*0.8)':y='(in_h-1920)/2 + 10*cos(t*0.6)'"
            )
            flash_in = ",fade=t=in:st=0:d=0.07:color=black" if idx > 0 else ""
            vf = f"{drift_crop},{dark_cc}{flash_in},fps=60,setsar=1"
            af = "highpass=f=120,lowpass=f=7500,acompressor=threshold=-20dB:ratio=3:attack=8:release=120,volume=1.38"
            run_cmd([
                "ffmpeg", "-y", "-ss", f"{st:.2f}", "-t", f"{cdur:.3f}", "-i", mkv,
                "-map", "0:v:0", "-map", "0:a:0", "-sn",
                "-vf", vf, "-af", af,
                "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", "60",
                "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
                seg,
            ], capture=True)
            seg_files.append(seg)

            txt = str(b.get("display_text") or "").strip()
            col = str(b.get("color") or ("gold" if is_climax else "white")).strip().lower()
            if txt:
                png = os.path.join(work_dir, f"txt_{idx:02d}.png")
                mov = os.path.join(work_dir, f"txt_{idx:02d}.mov")
                render_kinetic_text_png(txt, col, font_path, png, is_climax=is_climax)
                if is_climax:
                    t0 = max(cursor, cursor + cdur - 1.15)
                    t1 = cursor + cdur - 0.02
                else:
                    t0 = cursor + 0.30
                    t1 = min(cursor + cdur - 0.15, t0 + 2.10)
                render_animated_text_clip(png, mov, duration=max(0.6, t1 - t0), is_climax=is_climax)
                text_anim_specs.append((mov, round(t0, 3), round(t1, 3), is_climax))
            cursor += cdur

        # Drop clips: 6 beat-synced 3-phase Montage Velocity clips with Flash + Shake + RGB Split!
        for idx, (ts, d_dur) in enumerate(zip(chosen_drops, drop_durs)):
            seg = os.path.join(work_dir, f"drop_{idx:02d}.mp4")
            render_velocity_drop_clip(
                mkv=mkv,
                start_sec=ts,
                target_dur=d_dur,
                out_mp4=seg,
                dark_cc=dark_cc,
                heavy_hit=(idx in (0, 2, 4)),
            )
            seg_files.append(seg)
            cursor += d_dur

        total_dur = round(cursor, 2)
        concat_txt = os.path.join(work_dir, "concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as f:
            for sf in seg_files:
                f.write(f"file '{sf.replace(chr(92), '/')}'\n")

        raw_video = os.path.join(work_dir, "raw_concat.mp4")
        run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", raw_video], capture=True)

        # 6. Synthesize Riser (1s pre-drop) & Boom SFX + Mix BGM (-8dB build-up, 1s SILENCE, 0dB Drop!)
        riser_wav = synthesize_sfx_wav("riser", os.path.join(work_dir, "riser.wav"), duration=1.0)
        boom_wav = synthesize_sfx_wav("boom", os.path.join(work_dir, "boom.wav"), duration=1.15)

        silence_start = max(0.0, drop_sec - 1.0)
        riser_ms = int(round(silence_start * 1000))
        boom_ms = int(round(drop_sec * 1000))

        cmd = ["ffmpeg", "-y", "-i", raw_video, "-i", ncs_path, "-i", riser_wav, "-i", boom_wav]
        for mov, _, _, _ in text_anim_specs:
            cmd += ["-i", mov]

        fc: list[str] = []
        v_cur = "[0:v]"
        for i, (_, t0, t1, is_climax) in enumerate(text_anim_specs):
            inp_idx = 4 + i
            t_tag = f"[t{i}]"
            v_next = f"[v{i}]"
            fc.append(f"[{inp_idx}:v]setpts=PTS+{t0:.3f}/TB{t_tag}")
            if is_climax:
                ox = f"8*sin((t-{t0:.3f})*55)"
                oy = f"6*cos((t-{t0:.3f})*48)"
                fc.append(f"{v_cur}{t_tag}overlay=x='{ox}':y='{oy}':enable='between(t,{t0:.3f},{t1:.3f})':eof_action=pass{v_next}")
            else:
                fc.append(f"{v_cur}{t_tag}overlay=0:0:enable='between(t,{t0:.3f},{t1:.3f})':eof_action=pass{v_next}")
            v_cur = v_next

        fc.append(
            f"[1:a]atrim=0:{total_dur:.2f},asetpts=PTS-STARTPTS,"
            f"volume='if(lt(t,{silence_start:.3f}),0.36,if(lt(t,{drop_sec:.3f}),0.0,1.0))':eval=frame[bgm]"
        )
        fc.append(f"[2:a]adelay={riser_ms}|{riser_ms},volume=0.88[riser]")
        fc.append(f"[3:a]adelay={boom_ms}|{boom_ms},volume=0.98[boom]")
        fc.append(
            "[0:a][bgm][riser][boom]amix=inputs=4:duration=first:dropout_transition=0:normalize=0,"
            "alimiter=limit=0.95[aout]"
        )

        os.makedirs(os.path.dirname(os.path.abspath(out_mp4)), exist_ok=True)
        cmd += [
            "-filter_complex", ";".join(fc),
            "-map", v_cur, "-map", "[aout]",
            "-t", f"{total_dur:.2f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", "60",
            "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
            "-movflags", "+faststart",
            out_mp4,
        ]
        run_cmd(cmd, capture=True)

        info = {
            "output_mp4": out_mp4,
            "duration_sec": total_dur,
            "drop_sec": drop_sec,
            "mood": mood,
            "bgm": bgm_label,
            "ncs_credit": ncs_credit,
            "title_hook": plan.get("title_hook") or (buildup[-1].get("display_text") if buildup else "HYPE EDIT"),
            "buildup_count": len(buildup),
            "drop_count": len(chosen_drops),
        }
        print(f"[AUTO SHORT V2.1] DONE! {out_mp4} ({total_dur:.1f}s | drop={drop_sec:.2f}s | mood={mood} | BGM={bgm_label})")
        return info
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="Auto-Generate V2.1 Pro 9:16 Viral Anime Phonk Short")
    parser.add_argument("--mkv", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--theme", default="badass moments, epic fights, and best reactions")
    parser.add_argument("--ncs-dir", default="ncs_tracks")
    parser.add_argument("--ncs-track", default="")
    args = parser.parse_args()
    info = build_auto_short(args.mkv, args.out, args.theme, args.ncs_dir, args.ncs_track)
    meta_path = os.path.splitext(args.out)[0] + "_info.json"
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)


if __name__ == "__main__":
    main()