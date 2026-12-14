import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request


def run_cmd(cmd: list[str], capture: bool = False) -> str:
    res = subprocess.run(
        cmd,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    if res.returncode != 0:
        err = (res.stderr or "")[-500:]
        raise RuntimeError(f"Command failed ({res.returncode}): {err}")
    return res.stdout or ""


def get_duration(mkv: str) -> float:
    out = run_cmd(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            mkv,
        ],
        capture=True,
    ).strip()
    return float(out)


def parse_srt_text(raw: str) -> list[dict]:
    cues: list[dict] = []
    blocks = re.split(r"\r?\n\r?\n", (raw or "").strip())
    ts_re = re.compile(
        r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)"
    )
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = ts_re.search(lines[1]) or ts_re.search(lines[0])
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, m.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        text_lines = lines[2:] if ts_re.search(lines[1]) else lines[1:]
        text = re.sub(r"<[^>]+>|\{[^}]+\}", "", " ".join(text_lines)).strip()
        if text:
            cues.append({"start": start, "end": end, "text": text})
    return cues


def extract_eng_srt(mkv: str, srt_out: str) -> list[dict]:
    try:
        run_cmd(["ffmpeg", "-y", "-i", mkv, "-map", "0:s:0", srt_out], capture=True)
    except RuntimeError:
        print("[WARN] No embedded subtitle track found.")
        return []

    with open(srt_out, "r", encoding="utf-8", errors="ignore") as f:
        raw = f.read()
    return parse_srt_text(raw)


def fmt_ts(sec: float) -> str:
    m, s = divmod(int(max(0, sec)), 60)
    return f"{m:02d}:{s:02d}"


def fmt_capcut_ts(sec: float, fps: int = 30) -> str:
    """Format seconds as CapCut PC MM:SS:FF (default 30fps)."""
    sec = max(0.0, float(sec))
    total_frames = int(round(sec * fps))
    frames = total_frames % fps
    total_sec = total_frames // fps
    mins, secs = divmod(total_sec, 60)
    return f"{mins:02d}:{secs:02d}:{frames:02d}"


def fmt_srt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    total_ms = int(round(sec * 1000))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    h, rem = divmod(total_sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def get_clip_subtitles(cues: list[dict], clip_start: float, clip_dur: float) -> list[dict]:
    """Return subtitle cues overlapping [clip_start, clip_start + clip_dur] with clip-relative timestamps."""
    clip_end = clip_start + clip_dur
    matched: list[dict] = []
    for c in cues:
        if c["end"] <= clip_start + 0.05 or c["start"] >= clip_end - 0.05:
            continue
        rel_start = max(0.0, c["start"] - clip_start)
        rel_end = min(clip_dur, c["end"] - clip_start)
        if rel_end - rel_start < 0.05:
            continue
        matched.append({
            "rel_start": round(rel_start, 3),
            "rel_end": round(rel_end, 3),
            "ep_start": c["start"],
            "ep_end": c["end"],
            "text": c["text"],
        })
    return matched


def write_clip_srt(clip_subs: list[dict], srt_path: str) -> None:
    blocks: list[str] = []
    for idx, s in enumerate(clip_subs, start=1):
        blocks.append(
            f"{idx}\n{fmt_srt_ts(s['rel_start'])} --> {fmt_srt_ts(s['rel_end'])}\n{s['text']}"
        )
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(blocks) + ("\n" if blocks else ""))


def parse_ai_clips_json(text: str, safe_start: float, safe_end: float, default_dur: float) -> list[dict]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    m = re.search(r"\[.*\]", cleaned, re.DOTALL)
    if not m:
        return []
    raw_list = json.loads(m.group(0))
    if not isinstance(raw_list, list):
        return []

    valid: list[dict] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        try:
            st = float(item.get("start_sec", -1))
        except (TypeError, ValueError):
            continue
        if st < safe_start - 15.0 or st > safe_end:
            continue
        try:
            dur = float(item.get("duration_sec", default_dur))
        except (TypeError, ValueError):
            dur = default_dur
        dur = max(3.0, min(12.0, dur))
        tag = re.sub(r"[^a-zA-Z0-9_-]", "", str(item.get("tag") or "theme"))[:16] or "theme"
        reason = str(item.get("reason") or "").strip()[:120]
        valid.append({"start": round(st, 2), "dur": round(dur, 2), "tag": tag.upper(), "reason": reason})
    return valid


def pick_clips_with_ai(
    cues: list[dict],
    theme: str,
    max_clips: int,
    default_dur: float,
    safe_start: float,
    safe_end: float,
) -> list[dict]:
    """Use free Groq (primary) or Gemini (secondary) to pick exact timestamps matching ANY custom user theme."""
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if (not groq_key and not gemini_key) or not cues:
        return []

    safe_cues = [c for c in cues if safe_start <= c["start"] <= safe_end]
    step = max(1, len(safe_cues) // 240)
    transcript = "\n".join(f"[{int(c['start'])}s] {c['text']}" for c in safe_cues[::step][:240])

    prompt = f"""You are a pro anime AMV/TikTok/YouTube video editor selecting raw clips from an episode.

USER REQUESTED THEME / VIBE:
"{theme}"

TASK:
Read the timestamped episode transcript below and pick the {max_clips} BEST moments that match the user's requested theme ("{theme}").
- Avoid OP/ED songs or credits (stay strictly between {int(safe_start)}s and {int(safe_end)}s).
- Keep clips at least 10 seconds apart so they don't overlap.
- Choose a natural duration between 4.0 and 8.0 seconds per clip (default around {default_dur}s) so the key moment/reaction/action plays out cleanly.
- If the theme combines multiple vibes (e.g. "fight + comedy" or "badass + emotional"), give a balanced mix of all requested vibes.

OUTPUT FORMAT:
Return ONLY a valid JSON array (no markdown fences, no extra text) of up to {max_clips} objects:
[
  {{
    "start_sec": 342,
    "duration_sec": 5.5,
    "tag": "COMEDY",
    "reason": "Short 5-10 word description of the scene/dialogue"
  }}
]

EPISODE TRANSCRIPT (seconds):
{transcript}"""

    # 1. Groq (FREE)
    if groq_key:
        groq_models = ["llama-3.3-70b-versatile", "qwen/qwen3-32b", "llama-3.1-8b-instant"]
        try:
            m_req = urllib.request.Request(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {groq_key}", "User-Agent": "FrameVMax/2.0"},
            )
            with urllib.request.urlopen(m_req, timeout=15) as m_resp:
                m_data = json.loads(m_resp.read().decode("utf-8")).get("data") or []
            live = [
                m["id"] for m in m_data
                if isinstance(m.get("id"), str)
                and not any(x in m["id"].lower() for x in ("whisper", "guard", "tts", "embed", "playai"))
            ]
            if live:
                pref = [i for i in live if any(k in i.lower() for k in ("llama-3.3", "llama-4", "qwen", "llama-3.1"))]
                groq_models = pref + [i for i in live if i not in pref]
        except Exception as exc:
            print(f"[WARN] Groq model list fetch failed: {exc}")

        for g_model in groq_models[:3]:
            try:
                body = json.dumps({
                    "model": g_model,
                    "temperature": 0.4,
                    "messages": [
                        {"role": "system", "content": "Return ONLY a valid JSON array with no extra text."},
                        {"role": "user", "content": prompt},
                    ],
                }).encode("utf-8")
                req = urllib.request.Request(
                    "https://api.groq.com/openai/v1/chat/completions",
                    data=body,
                    headers={
                        "Authorization": f"Bearer {groq_key}",
                        "Content-Type": "application/json",
                        "User-Agent": "FrameVMax/2.0",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                picks = parse_ai_clips_json(data["choices"][0]["message"]["content"], safe_start, safe_end, default_dur)
                if picks:
                    print(f"[AI/GROQ] Selected {len(picks)} clips matching theme '{theme}' using {g_model}")
                    return picks[:max_clips]
            except Exception as exc:
                print(f"[WARN] Groq ({g_model}) failed: {exc}")

    # 2. Gemini (FREE fallback)
    if gemini_key:
        for model_name in ["gemini-2.5-flash", "gemini-2.0-flash"]:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
                body = json.dumps({
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
                }).encode("utf-8")
                req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                txt = data["candidates"][0]["content"]["parts"][0]["text"]
                picks = parse_ai_clips_json(txt, safe_start, safe_end, default_dur)
                if picks:
                    print(f"[AI/GEMINI] Selected {len(picks)} clips matching theme '{theme}' using {model_name}")
                    return picks[:max_clips]
            except Exception as exc:
                print(f"[WARN] Gemini ({model_name}) failed: {exc}")

    return []


def fallback_pick_clips(cues: list[dict], theme: str, max_clips: int, default_dur: float, safe_start: float, safe_end: float) -> list[dict]:
    """Smart offline fallback if no API key is configured."""
    print("[INFO] Using offline keyword/spread fallback (add GROQ_API_KEY or GEMINI_API_KEY for full AI theme matching).")
    theme_words = [w for w in re.findall(r"[a-zA-Z]{3,}", theme.lower())]
    safe_cues = [c for c in cues if safe_start <= c["start"] <= safe_end]

    def score(c: dict) -> float:
        low = c["text"].lower()
        sc = 1.0
        for tw in theme_words:
            if tw in low:
                sc += 4.0
        if "!" in c["text"] or "?" in c["text"]:
            sc += 1.5
        return sc

    picks: list[dict] = []
    for c in sorted(safe_cues, key=score, reverse=True):
        if len(picks) >= max_clips:
            break
        st = max(safe_start, c["start"] - 1.0)
        if all(abs(st - p["start"]) >= 12.0 for p in picks):
            picks.append({"start": round(st, 2), "dur": default_dur, "tag": "SCENE", "reason": c["text"][:90]})

    # Spread remaining evenly if subtitles were missing
    if len(picks) < max_clips:
        span = (safe_end - safe_start) / max(1, max_clips)
        for i in range(max_clips):
            if len(picks) >= max_clips:
                break
            st = round(safe_start + i * span, 2)
            if all(abs(st - p["start"]) >= 10.0 for p in picks):
                picks.append({"start": st, "dur": default_dur, "tag": "SCENE", "reason": "Evenly spaced episode highlight"})
    return picks


def parse_custom_times(raw: str) -> list[float]:
    times: list[float] = []
    for tok in re.split(r"[,\s]+", (raw or "").strip()):
        if not tok:
            continue
        parts = tok.split(":")
        try:
            if len(parts) == 2:
                times.append(int(parts[0]) * 60 + float(parts[1]))
            elif len(parts) == 3:
                times.append(int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
            else:
                times.append(float(tok))
        except ValueError:
            pass
    return times


def main():
    parser = argparse.ArgumentParser(description="AI Theme-Based Clean 1080p Anime Clip Extractor")
    parser.add_argument("--mkv", required=True, help="Path to source MKV/MP4 file")
    parser.add_argument("--out", required=True, help="Output directory for clean clips")
    parser.add_argument("--theme", default="best hype, badass, emotional, and funny moments", help="Any custom theme/vibe you want!")
    parser.add_argument("--max-clips", type=int, default=14, help="Total clips to extract (default: 14)")
    parser.add_argument("--clip-dur", type=float, default=5.5, help="Default duration per clip in seconds")
    parser.add_argument("--custom-times", default="", help="Optional exact MM:SS timestamps to always include")
    args = parser.parse_args()

    if not os.path.exists(args.mkv):
        print(f"[ERROR] File not found: {args.mkv}")
        sys.exit(1)

    os.makedirs(args.out, exist_ok=True)
    subs_dir = os.path.join(args.out, "clip_subtitles")
    os.makedirs(subs_dir, exist_ok=True)

    dur = get_duration(args.mkv)
    safe_start = min(115.0, max(10.0, dur * 0.08))
    safe_end = max(safe_start + 60.0, dur - min(115.0, dur * 0.08))
    print(f"Loaded: {os.path.basename(args.mkv)} ({fmt_ts(dur)}) | Theme: {args.theme}")

    srt_path = os.path.join(args.out, "episode_subtitles.srt")
    cues = extract_eng_srt(args.mkv, srt_path)

    selected: list[dict] = []
    for cts in parse_custom_times(args.custom_times):
        near = [c["text"] for c in cues if abs(c["start"] - cts) <= 4.0]
        selected.append({"start": cts, "dur": args.clip_dur, "tag": "CUSTOM", "reason": near[0] if near else "Custom Timestamp"})

    rem = max(0, args.max_clips - len(selected))
    if rem > 0:
        ai_picks = pick_clips_with_ai(cues, args.theme, rem, args.clip_dur, safe_start, safe_end)
        if not ai_picks:
            ai_picks = fallback_pick_clips(cues, args.theme, rem, args.clip_dur, safe_start, safe_end)
        selected.extend(ai_picks[:rem])

    selected.sort(key=lambda x: x["start"])

    log_lines = [
        f"Source: {os.path.basename(args.mkv)} ({fmt_ts(dur)}) | Theme: {args.theme}",
        "Timestamps inside each clip are relative to clip start (00:00:00 = start of that clip, CapCut 30fps MM:SS:FF).\n",
    ]
    print(f"\nExporting {len(selected)} clean 1080p subtitle-free clips + per-clip timestamps...\n")

    for i, item in enumerate(selected, start=1):
        ts = max(0.0, min(dur - 2.0, item["start"]))
        cdur = item["dur"]
        tag = item["tag"]
        reason = item["reason"]
        base_name = f"clip_{i:02d}_{tag.lower()}_{fmt_ts(ts).replace(':', 'm')}s"
        out_mp4 = os.path.join(args.out, f"{base_name}.mp4")
        print(f"  [{i:02d}/{len(selected)}] {fmt_ts(ts)} ({cdur:.1f}s | {tag}) -> {reason[:70]}")
        run_cmd(
            [
                "ffmpeg", "-y", "-threads", "0",
                "-ss", f"{ts:.2f}",
                "-i", args.mkv,
                "-t", f"{cdur:.2f}",
                "-map", "0:v:0", "-map", "0:a:0", "-sn",
                "-c:v", "libx264", "-preset", "fast", "-crf", "16",
                "-pix_fmt", "yuv420p", "-g", "15",
                "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
                "-movflags", "+faststart",
                out_mp4,
            ],
            capture=True,
        )

        clip_subs = get_clip_subtitles(cues, ts, cdur)
        if clip_subs:
            write_clip_srt(clip_subs, os.path.join(subs_dir, f"{base_name}.srt"))

        log_lines.append(f"=== {base_name}.mp4 | Episode {fmt_ts(ts)} ({cdur:.1f}s) | {tag} ===")
        if clip_subs:
            for s in clip_subs:
                log_lines.append(
                    f"  [{fmt_capcut_ts(s['rel_start'])} -> {fmt_capcut_ts(s['rel_end'])}] ({s['rel_start']:.2f}s - {s['rel_end']:.2f}s) {s['text']}"
                )
        else:
            log_lines.append(f"  [No dialogue / pure action] ({reason})")
        log_lines.append("")

    summary_txt = os.path.join(args.out, "clips_guide.txt")
    with open(summary_txt, "w", encoding="utf-8") as f:
        f.write("\n".join(log_lines) + "\n")

    print(f"\nDONE! {len(selected)} clean clips + per-clip subtitles saved to: {args.out}")


if __name__ == "__main__":
    main()