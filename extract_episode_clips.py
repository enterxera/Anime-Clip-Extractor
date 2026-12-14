#!/usr/bin/env python3
"""
FrameVMax Auto 9:16 Viral Anime Phonk Short Builder
===================================================
Builds a ready-to-upload 9:16 (1080x1920, 60fps) anime hype Short directly from an episode MKV:
1. AI Director (Groq/Gemini) picks ONLY the essential 3-4 escalating build-up dialogue clips +
   climax punchline in true storytelling order (discarding filler/unnecessary scenes).
2. Motion-energy filter scores action windows and REJECTS static/talking clips for the drop half.
3. Uses real NCS Phonk tracks from `ncs_tracks/` (auto-detecting mega bass drop via librosa)
   with 1-second pre-drop silence + synthesized Whoosh/Riser + Sub-Bass Boom SFX.
4. Renders Montserrat Bold kinetic texts with thick black stroke & color-matched glow
   (White / Cyan / Purple / Red / Gold), White Flash transitions, Impact Shakes, and Dark Cinema CC.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import shutil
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
    "red": ((255, 70, 70), (255, 20, 35)),
    "gold": ((255, 218, 79), (255, 175, 0)),
}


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


def pick_ncs_track(ncs_dir: str, requested_name: str = "") -> str:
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
    return random.choice(tracks)


def detect_mega_drop(audio_path: str, min_drop: float = 13.0, max_drop: float = 24.5) -> float:
    """Detect the biggest low-frequency bass drop surge between min_drop and max_drop seconds."""
    try:
        import librosa
        import numpy as np

        y, sr = librosa.load(audio_path, sr=22050, duration=max_drop + 6.0, mono=True)
        if y.size == 0:
            return 20.0
        stft = np.abs(librosa.stft(y, n_fft=2048, hop_length=512))
        freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
        bass = stft[freqs <= 160.0, :].mean(axis=0)
        times = librosa.frames_to_time(np.arange(len(bass)), sr=sr, hop_length=512)

        # Rolling contrast: compare 1.5s AFTER t vs 1.5s BEFORE t to catch true drop slams
        win_frames = max(4, int(1.5 * sr / 512))
        scores = np.zeros_like(bass)
        for idx in range(win_frames, len(bass) - win_frames):
            t = times[idx]
            if min_drop <= t <= max_drop:
                before = float(bass[idx - win_frames : idx].mean())
                after = float(bass[idx : idx + win_frames].mean())
                scores[idx] = (after - before * 0.85) * 1.6 + after * 0.4
        best_idx = int(np.argmax(scores))
        drop_sec = float(times[best_idx]) if scores[best_idx] > 0 else 20.0

        # Snap to nearest tracked beat within 0.2s
        _, beats = librosa.beat.beat_track(y=y, sr=sr, units="frames")
        beat_t = librosa.frames_to_time(beats, sr=sr)
        if len(beat_t) > 0:
            nearest = float(beat_t[int(np.argmin(np.abs(beat_t - drop_sec)))])
            if abs(nearest - drop_sec) <= 0.20:
                drop_sec = nearest
        print(f"[AUDIO] Detected mega bass drop at {drop_sec:.2f}s in {os.path.basename(audio_path)}")
        return round(drop_sec, 2)
    except Exception as exc:
        print(f"[AUDIO] Drop detection fallback ({exc}) -> 20.0s")
        return 20.0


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
        if kind == "riser":
            freq = 140.0 + 950.0 * (p ** 2.1)
            tone = math.sin(2.0 * math.pi * freq * t) * 0.35
            whoosh = noise * (p ** 2.4) * 0.48
            env = math.sin(math.pi * min(1.0, p * 0.96)) * (0.25 + 0.75 * p)
            s = math.tanh((tone + whoosh) * env * 1.4) * 0.78
        else:  # boom
            freq = 44.0 + 130.0 * math.exp(-t * 18.0)
            sub = math.sin(2.0 * math.pi * freq * t) * math.exp(-t * 4.2)
            punch = noise * math.exp(-t * 32.0) * 0.55
            s = math.tanh((sub * 1.8 + punch) * 1.3) * 0.92
        val = int(max(-0.98, min(0.98, s)) * 32767)
        buf.extend(struct.pack("<hh", val, val))
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))
    return out_wav


def synthesize_fallback_phonk(out_wav: str, duration: float, drop_sec: float) -> str:
    """Fallback dark phonk beat if user hasn't added any .mp3 files to ncs_tracks/ yet."""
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


def score_motion_window(mkv: str, start_sec: float, dur: float = 3.5) -> float:
    """Measure visual motion/sakuga energy using FFmpeg scdet so static talking shots are REJECTED."""
    try:
        res = subprocess.run(
            [
                "ffmpeg", "-v", "info",
                "-ss", f"{start_sec:.2f}", "-t", f"{dur:.2f}",
                "-i", mkv,
                "-vf", "scale=160:-2,fps=6,scdet=t=100",
                "-an", "-f", "null", "-",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=25,
        )
        scores = [float(m) for m in re.findall(r"lavfi\.scd\.mafd:\s*([0-9.]+)", res.stderr or "")]
        if not scores:
            return 0.0
        # Mean motion + peak action burst bonus
        return round(sum(scores) / len(scores) + max(scores) * 0.25, 3)
    except Exception:
        return 0.0


def ai_direct_short_plan(
    cues: list[dict],
    theme: str,
    safe_start: float,
    safe_end: float,
) -> dict:
    """Ask Groq/Gemini to select ONLY the essential escalating build-up clips + climax punchline + drop action candidates."""
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if (not groq_key and not gemini_key) or not cues:
        return {}

    safe_cues = [c for c in cues if safe_start <= c["start"] <= safe_end]
    step = max(1, len(safe_cues) // 240)
    transcript = "\n".join(f"[{c['start']:.1f}s] {c['text']}" for c in safe_cues[::step][:240])

    prompt = f"""You are a viral anime TikTok/YouTube Shorts AMV editor (UNIQUE. / Dark Phonk style).

USER THEME: "{theme}"

Read the timestamped episode transcript and design a tight, escalating 35-second viral AMV Short.
Reject boring filler or exposition! Pick ONLY the sharpest moments in TRUE STORYTELLING ORDER:
1. "buildup": Exactly 4 escalating dialogue clips leading up to the drop:
   - Clips 1-3: Tension, threat, shock, or badass setup lines (each 3.5s-5.0s).
   - Clip 4 (FINAL PRE-DROP CLIMAX): The single most badass/iconic 1-3 word punchline or reveal (e.g. "BEGONE.", "GOLDEN FRIEZA.", "DIE.", "I'M JUST GETTING STARTED.") whose punchline hits at the END of the clip!
   - For each build-up clip, also provide a short 2-4 word ALL-CAPS "display_text" and a "color" from ["white", "cyan", "purple", "red", "gold"] (make Clip 4 "gold" or "red").
2. "drop_candidates": 6 timestamps (seconds) of the highest-action fight/explosion/climax moments in the episode (at least 12s apart, strictly between {int(safe_start)}s and {int(safe_end)}s). Our motion detector will automatically reject static shots and keep the top 4 sakuga action bursts.

Return ONLY valid JSON (no markdown fences):
{{
  "title_hook": "SHORT 2-3 WORD HOOK TITLE",
  "buildup": [
    {{"start_sec": 147.0, "duration_sec": 4.0, "display_text": "YOU AREN'T BLUFFING.", "color": "cyan"}},
    {{"start_sec": 244.0, "duration_sec": 4.2, "display_text": "THAT'S FRIEZA?!", "color": "white"}},
    {{"start_sec": 487.0, "duration_sec": 5.0, "display_text": "BLOW YOU TO PIECES.", "color": "red"}},
    {{"start_sec": 256.0, "duration_sec": 5.5, "display_text": "GOLDEN FRIEZA", "color": "gold"}}
  ],
  "drop_candidates": [594.0, 754.0, 1055.0, 478.0, 831.0, 1110.0]
}}

TRANSCRIPT:
{transcript}"""

    def _parse(raw: str) -> dict:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not m:
            return {}
        obj = json.loads(m.group(0))
        if isinstance(obj, dict) and isinstance(obj.get("buildup"), list) and len(obj["buildup"]) >= 2:
            return obj
        return {}

    if groq_key:
        for model in ("llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
            try:
                body = json.dumps({
                    "model": model,
                    "temperature": 0.35,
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
                    print(f"[AI DIRECTOR] Built storytelling Short plan via Groq ({model})")
                    return parsed
            except Exception as exc:
                print(f"[WARN] Groq Short Director failed ({model}): {exc}")

    if gemini_key:
        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
                body = json.dumps({
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.35, "responseMimeType": "application/json"},
                }).encode("utf-8")
                req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parsed = _parse(data["candidates"][0]["content"]["parts"][0]["text"])
                if parsed:
                    print(f"[AI DIRECTOR] Built storytelling Short plan via Gemini ({model})")
                    return parsed
            except Exception as exc:
                print(f"[WARN] Gemini Short Director failed ({model}): {exc}")

    return {}


def render_kinetic_text_png(
    text: str,
    color_name: str,
    font_path: str,
    out_png: str,
    width: int = 1080,
    height: int = 1920,
    is_climax: bool = False,
) -> str:
    """Render bold Montserrat kinetic text with thick black stroke + colored outer glow."""
    fill_rgb, glow_rgb = GLOW_PALETTE.get(color_name.lower(), GLOW_PALETTE["white"])
    label = re.sub(r"\s+", " ", (text or "").strip().upper())
    font_size = 128 if is_climax else 94
    stroke_w = 10 if is_climax else 8
    max_w = int(width * 0.86)

    def _load(sz: int):
        return ImageFont.truetype(font_path, sz) if font_path else ImageFont.load_default()

    dummy = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(dummy)
    font = _load(font_size)

    def _wrap(fnt) -> list[str]:
        words = label.split()
        if is_climax and len(words) == 2:
            return words  # Stack 2-word climax like GOLDEN / FRIEZA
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
    while font_size > 52:
        if all(
            (ddraw.textbbox((0, 0), ln, font=font, stroke_width=stroke_w)[2]
             - ddraw.textbbox((0, 0), ln, font=font, stroke_width=stroke_w)[0]) <= max_w
            for ln in lines
        ):
            break
        font_size -= 6
        font = _load(font_size)
        lines = _wrap(font)

    line_gap = int(font_size * 1.15)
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
        gdraw.text((tx, ty), ln, font=font, fill=(*glow_rgb, 255), stroke_width=18, stroke_fill=(*glow_rgb, 255))

    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    canvas = Image.alpha_composite(canvas, glow.filter(ImageFilter.GaussianBlur(radius=32)))
    canvas = Image.alpha_composite(canvas, glow.filter(ImageFilter.GaussianBlur(radius=12)))

    fdraw = ImageDraw.Draw(canvas)
    for tx, ty, ln in positions:
        fdraw.text((tx + 6, ty + 8), ln, font=font, fill=(0, 0, 0, 220), stroke_width=stroke_w, stroke_fill=(0, 0, 0, 220))
        fdraw.text((tx, ty), ln, font=font, fill=(*fill_rgb, 255), stroke_width=stroke_w, stroke_fill=(5, 5, 10, 255))

    canvas.save(out_png, "PNG")
    return out_png


def build_auto_short(
    mkv: str,
    out_mp4: str,
    theme: str,
    ncs_dir: str = "ncs_tracks",
    ncs_track_name: str = "",
) -> dict:
    """End-to-end 9:16 Viral Anime Phonk Short builder."""
    dur = get_duration(mkv)
    safe_start = min(115.0, max(10.0, dur * 0.08))
    safe_end = max(safe_start + 60.0, dur - min(115.0, dur * 0.08))

    work_dir = tempfile.mkdtemp(prefix="auto_short_")
    try:
        srt_path = os.path.join(work_dir, "episode.srt")
        cues = extract_eng_srt(mkv, srt_path)
        font_path = ensure_montserrat_font(os.path.join(work_dir, "fonts"))

        # 1. Pick real NCS Phonk track (or synthesize fallback) & detect mega drop
        ncs_path = pick_ncs_track(ncs_dir, ncs_track_name)
        if ncs_path:
            drop_sec = detect_mega_drop(ncs_path, min_drop=14.0, max_drop=23.5)
            bgm_label = Path(ncs_path).stem
        else:
            drop_sec = 19.5
            ncs_path = synthesize_fallback_phonk(os.path.join(work_dir, "fallback_phonk.wav"), 38.0, drop_sec)
            bgm_label = "Original Dark Phonk Beat (Add .mp3 tracks to ncs_tracks/ for real NCS music)"

        # 2. AI Director storytelling plan (or smart offline fallback)
        plan = ai_direct_short_plan(cues, theme, safe_start, safe_end)
        buildup = plan.get("buildup") or []
        drop_cands = plan.get("drop_candidates") or []

        if len(buildup) < 3:
            safe_cues = [c for c in cues if safe_start <= c["start"] <= safe_end]
            exclam = [c for c in safe_cues if "!" in c["text"] or "?" in c["text"]] or safe_cues
            picks = exclam[:: max(1, len(exclam) // 4)][:4]
            colors = ["white", "cyan", "red", "gold"]
            buildup = [
                {
                    "start_sec": max(safe_start, c["start"] - 0.5),
                    "duration_sec": 4.5,
                    "display_text": " ".join(c["text"].split()[:4]).upper(),
                    "color": colors[i % len(colors)],
                }
                for i, c in enumerate(picks)
            ]

        if len(drop_cands) < 4:
            span = (safe_end - safe_start) / 8.0
            drop_cands = [round(safe_start + (i + 1) * span, 1) for i in range(7)]

        # 3. Motion-Score Filter: strictly REJECT static/talking clips for the Drop half!
        print(f"[MOTION] Scanning {len(drop_cands)} drop candidates to reject static shots...")
        scored_drops: list[tuple[float, float]] = []
        for ts in drop_cands:
            try:
                t = max(safe_start, min(safe_end - 4.0, float(ts)))
            except (TypeError, ValueError):
                continue
            sc = score_motion_window(mkv, t, dur=3.5)
            scored_drops.append((sc, t))
            print(f"  candidate {fmt_ts(t)} -> motion={sc:.2f}")
        scored_drops.sort(key=lambda x: x[0], reverse=True)
        chosen_drops: list[float] = []
        for _, t in scored_drops:
            if all(abs(t - prev) >= 8.0 for prev in chosen_drops):
                chosen_drops.append(t)
            if len(chosen_drops) >= 4:
                break
        chosen_drops.sort()

        # 4. Fit build-up clip durations so Climax Clip ends EXACTLY at drop_sec!
        buildup = buildup[:4]
        raw_sum = sum(max(2.5, float(b.get("duration_sec", 4.5))) for b in buildup)
        scale_f = drop_sec / max(1.0, raw_sum)
        for b in buildup:
            b["fit_dur"] = round(max(2.2, float(b.get("duration_sec", 4.5)) * scale_f), 3)
        # Adjust last build-up clip so sum == drop_sec exactly
        diff = round(drop_sec - sum(b["fit_dur"] for b in buildup), 3)
        buildup[-1]["fit_dur"] = round(max(2.0, buildup[-1]["fit_dur"] + diff), 3)

        # 5. Render 9:16 Dark Cinema CC segments
        dark_cc = (
            "eq=contrast=1.24:saturation=1.22:brightness=-0.04,"
            "unsharp=5:5:0.8:5:5:0.0,vignette=PI/4.5"
        )
        seg_files: list[str] = []
        overlay_specs: list[tuple[str, float, float]] = []
        cursor = 0.0

        # Build-up clips (KEEP original Japanese voice with vocal polish!)
        for idx, b in enumerate(buildup):
            st = max(0.0, min(dur - 3.0, float(b["start_sec"])))
            cdur = float(b["fit_dur"])
            seg = os.path.join(work_dir, f"buildup_{idx:02d}.mp4")
            vf = f"scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,{dark_cc},fps=60,setsar=1"
            af = "highpass=f=120,lowpass=f=7500,acompressor=threshold=-20dB:ratio=3:attack=8:release=120,volume=1.35"
            run_cmd([
                "ffmpeg", "-y", "-ss", f"{st:.2f}", "-t", f"{cdur:.3f}", "-i", mkv,
                "-map", "0:v:0", "-map", "0:a:0", "-sn",
                "-vf", vf, "-af", af,
                "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", "60",
                "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
                seg,
            ], capture=True)
            seg_files.append(seg)

            is_climax = (idx == len(buildup) - 1)
            txt = str(b.get("display_text") or "").strip()
            col = str(b.get("color") or ("gold" if is_climax else "white")).strip().lower()
            if txt:
                png = os.path.join(work_dir, f"txt_{idx:02d}.png")
                render_kinetic_text_png(txt, col, font_path, png, is_climax=is_climax)
                if is_climax:
                    # Show climax punchline right during the 1-second pre-drop silence!
                    t0 = max(cursor, cursor + cdur - 1.15)
                    t1 = cursor + cdur - 0.02
                else:
                    t0 = cursor + 0.35
                    t1 = min(cursor + cdur - 0.15, t0 + 1.85)
                overlay_specs.append((png, round(t0, 3), round(t1, 3)))
            cursor += cdur

        # Drop action clips (MUTED + White Flash 0.12s + Impact Shake on Drop & Climax + 60fps!)
        drop_clip_dur = 3.6
        for idx, ts in enumerate(chosen_drops):
            seg = os.path.join(work_dir, f"drop_{idx:02d}.mp4")
            shake = (
                "scale=1210:2150:force_original_aspect_ratio=increase:flags=lanczos,crop=1210:2150,"
                "crop=w=1080:h=1920:x='(in_w-out_w)/2+20*sin(t*58)*exp(-t*5.5)':y='(in_h-out_h)/2+16*cos(t*50)*exp(-t*5.5)'"
                if idx in (0, 2)
                else "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920"
            )
            vf = f"{shake},setpts=0.92*PTS,{dark_cc},fade=t=in:st=0:d=0.12:color=white,fps=60,setsar=1"
            run_cmd([
                "ffmpeg", "-y", "-ss", f"{ts:.2f}", "-t", f"{drop_clip_dur * 1.2:.2f}", "-i", mkv,
                "-f", "lavfi", "-t", f"{drop_clip_dur:.2f}", "-i", "anullsrc=r=48000:cl=stereo",
                "-map", "0:v:0", "-map", "1:a:0", "-sn",
                "-t", f"{drop_clip_dur:.2f}",
                "-vf", vf,
                "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", "60",
                "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
                seg,
            ], capture=True)
            seg_files.append(seg)
            cursor += drop_clip_dur

        total_dur = round(cursor, 2)
        concat_txt = os.path.join(work_dir, "concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as f:
            for sf in seg_files:
                f.write(f"file '{sf.replace(chr(92), '/')}'\n")

        raw_video = os.path.join(work_dir, "raw_concat.mp4")
        run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", raw_video], capture=True)

        # 6. Synthesize Riser (1s pre-drop) & Boom SFX + Mix BGM (-8dB build-up, 1s SILENCE, 0dB Drop!)
        riser_wav = synthesize_sfx_wav("riser", os.path.join(work_dir, "riser.wav"), duration=1.0)
        boom_wav = synthesize_sfx_wav("boom", os.path.join(work_dir, "boom.wav"), duration=1.1)

        silence_start = max(0.0, drop_sec - 1.0)
        riser_ms = int(round(silence_start * 1000))
        boom_ms = int(round(drop_sec * 1000))

        cmd = ["ffmpeg", "-y", "-i", raw_video, "-i", ncs_path, "-i", riser_wav, "-i", boom_wav]
        for png, _, _ in overlay_specs:
            cmd += ["-loop", "1", "-t", f"{total_dur:.2f}", "-i", png]

        fc: list[str] = []
        v_cur = "[0:v]"
        for i, (_, t0, t1) in enumerate(overlay_specs):
            inp_idx = 4 + i
            v_next = f"[v{i}]"
            fc.append(f"{v_cur}[{inp_idx}:v]overlay=0:0:enable='between(t,{t0:.3f},{t1:.3f})':shortest=1{v_next}")
            v_cur = v_next

        # Audio filtergraph: BGM ducked to 0.38 (-8.4dB) during build-up, 0.0 during 1s silence, 1.0 on drop!
        fc.append(
            f"[1:a]atrim=0:{total_dur:.2f},asetpts=PTS-STARTPTS,"
            f"volume='if(lt(t,{silence_start:.3f}),0.38,if(lt(t,{drop_sec:.3f}),0.0,1.0))':eval=frame[bgm]"
        )
        fc.append(f"[2:a]adelay={riser_ms}|{riser_ms},volume=0.85[riser]")
        fc.append(f"[3:a]adelay={boom_ms}|{boom_ms},volume=0.95[boom]")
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
            "bgm": bgm_label,
            "title_hook": plan.get("title_hook") or (buildup[-1].get("display_text") if buildup else "HYPE EDIT"),
            "buildup_count": len(buildup),
            "drop_count": len(chosen_drops),
        }
        print(f"[AUTO SHORT] DONE! {out_mp4} ({total_dur:.1f}s | drop={drop_sec:.2f}s | BGM={bgm_label})")
        return info
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="Auto-Generate 9:16 Viral Anime Phonk Short")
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