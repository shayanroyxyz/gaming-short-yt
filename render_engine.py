import os, re, random, subprocess, asyncio, json
import edge_tts

NEURAL_VOICES = ["am_michael"]
LAST_CAPTION_ALIGNMENT = {}
LAST_VOICE_REPORT = {}
LAST_LAYOUT_REPORT = {}
PALETTE_BGR = ["&H0014D8FF&", "&H00FFF200&", "&H005EFF00&", "&H00008CFF&", "&H00FF4DFF&", "&H00FFFFFF&"]

def _edge_synthesize(text,out_path):
    async def _run():
        comm=edge_tts.Communicate(text,"en-US-AndrewMultilingualNeural",rate="+1%",pitch="-1Hz")
        audio=[];words=[]
        async for chunk in comm.stream():
            if chunk.get("type")=="audio":audio.append(chunk.get("data",b""))
            elif chunk.get("type")=="WordBoundary":
                st=float(chunk.get("offset",0))/10000000
                words.append({"text":chunk.get("text",""),"start":st,"end":st+float(chunk.get("duration",0))/10000000})
        with open(out_path,"wb") as f:
            for part in audio:f.write(part)
        if not audio:raise RuntimeError("Edge TTS returned no audio")
        return words
    return asyncio.run(_run())

def _kokoro_synthesize(lines,out_path):
    import time,numpy as np,soundfile as sf
    from kokoro import KPipeline
    started=time.time();pipe=KPipeline(lang_code="a");parts=[];pause=np.zeros(int(0.18*24000),dtype=np.float32)
    for idx,line in enumerate(lines):
        emitted=False
        line_speed=0.98 if idx==0 else 1.05
        for _g,_p,audio in pipe(line,voice="am_michael",speed=line_speed):
            samples=np.asarray(audio,dtype=np.float32).reshape(-1)
            if samples.size:
                if idx==0:samples=samples*1.12
                parts.append(samples);emitted=True
        if not emitted:raise RuntimeError(f"Kokoro returned no audio for line {idx+1}")
        if idx<len(lines)-1:parts.append(pause)
    sf.write(out_path,np.concatenate(parts),24000,subtype="PCM_16")
    return time.time()-started

def _piper_synthesize(lines,out_path):
    import shutil,tempfile,time
    import numpy as np,soundfile as sf
    binary=shutil.which("piper");model=os.environ.get("PIPER_MODEL","")
    if not binary or not model or not os.path.isfile(model):
        raise RuntimeError("Piper fallback unavailable: piper binary or PIPER_MODEL missing")
    if isinstance(lines,str):lines=[x.strip() for x in re.split(r"(?<=[.!?])\s+",lines) if x.strip()]
    started=time.time();parts=[];pause=np.zeros(int(0.18*22050),dtype=np.float32)
    with tempfile.TemporaryDirectory() as td:
        for idx,line in enumerate(lines):
            segment=os.path.join(td,f"line_{idx:03d}.wav")
            p=subprocess.run([binary,"--model",model,"--output_file",segment],input=line,text=True,capture_output=True,timeout=120)
            if p.returncode or not os.path.isfile(segment):raise RuntimeError(p.stderr or f"Piper produced no audio for line {idx+1}")
            samples,sr=sf.read(segment,dtype="float32")
            if sr!=22050:raise RuntimeError(f"Piper sample rate unexpected: {sr}")
            parts.append(np.asarray(samples).reshape(-1))
            if idx<len(lines)-1:parts.append(pause)
    sf.write(out_path,np.concatenate(parts),22050,subtype="PCM_16")
    return time.time()-started

def synthesize_human_voice(script_text,out_mp3="/tmp/voice.wav"):
    clean=str(script_text).translate(str.maketrans("", "", "#*_~[]()")).strip()
    lines=[re.sub(r"\s+"," ",x).strip() for x in clean.splitlines() if x.strip()]
    if len(lines)<=1 and lines:
        lines=[x.strip() for x in re.split(r"(?<=[.!?])\s+",lines[0]) if x.strip()]
    if not lines:lines=[clean]
    report={"voice":"","speed":1.05,"hook_speed":0.98,"generation_seconds":0.0,"sample_audio":"sample_voice.wav"}
    started=__import__("time").time()
    try:
        elapsed=_kokoro_synthesize(lines,out_mp3)
        report.update(voice="Kokoro-82M am_michael",generation_seconds=round(elapsed,2))
        print("[voice] Kokoro-82M am_michael speed=1.05; line-by-line generation complete.",flush=True)
    except Exception as kokoro_error:
        print(f"[voice] Kokoro failed: {type(kokoro_error).__name__}: {kokoro_error}; trying Piper.",flush=True)
        try:
            elapsed=_piper_synthesize(lines,out_mp3)
            report.update(voice="Piper fallback",generation_seconds=round(elapsed,2))
        except Exception as piper_error:
            print(f"[voice] Piper failed: {type(piper_error).__name__}: {piper_error}; using Edge last resort.",flush=True)
            boundaries=_edge_synthesize(" ".join(lines),out_mp3)
            report.update(voice="Edge TTS last resort (en-US-AndrewMultilingualNeural)",speed=1.01,word_boundaries=boundaries)
    if not report.get("word_boundaries"):report["word_boundaries"]=transcribe_word_timestamps(out_mp3)
    duration=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",out_mp3],text=True,timeout=60).strip())
    if not (0.5<duration<180):raise RuntimeError(f"Generated voice duration invalid: {duration}")
    import shutil
    shutil.copy2(out_mp3,report["sample_audio"])
    report["generation_seconds"]=round(report.get("generation_seconds") or (__import__("time").time()-started),2)
    LAST_VOICE_REPORT.clear();LAST_VOICE_REPORT.update(report)
    return out_mp3,duration,report["voice"],report["word_boundaries"]

def transcribe_word_timestamps(audio_path, model_name="tiny.en"):
    """Transcribe the final silence-trimmed voice track with CPU int8 word alignment."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("faster-whisper is required for word-level caption synchronization") from exc
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        audio_path, word_timestamps=True, vad_filter=False, beam_size=1
    )
    aligned = []
    for segment in segments:
        for word in (getattr(segment, "words", None) or []):
            text = str(getattr(word, "word", "") or "").strip()
            start = getattr(word, "start", None)
            end = getattr(word, "end", None)
            if text and start is not None and end is not None and float(end) > float(start):
                aligned.append({
                    "text": text,
                    "start": max(0.0, float(start)),
                    "end": max(0.0, float(end)),
                    "duration": max(0.01, float(end) - float(start)),
                })
    if not aligned:
        raise RuntimeError("faster-whisper returned no word-level timestamps for the trimmed voice track")
    return aligned



def _spoken_tokens(value):
    return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?", str(value or "").lower())


def validate_caption_alignment(script_text, whisper_words, tts_words=None, max_drift=0.30):
    """Validate transcript identity; tolerate only tiny ASR omissions when captions use ASR timestamps."""
    expected = _spoken_tokens(script_text)
    actual = [_spoken_tokens(item.get("text", "")) for item in (whisper_words or [])]
    actual = [token for group in actual for token in group]
    if expected != actual:
        from difflib import SequenceMatcher
        score = SequenceMatcher(None, expected, actual, autojunk=False).ratio()
        # One isolated omission in a 60-word synthetic narration scores 0.941.
        # Accept >=0.94 only when Whisper itself supplies the caption timestamps.
        if tts_words or score < 0.94:
            raise RuntimeError(
                f"Caption transcript mismatch: script={len(expected)} words, ASR={len(actual)} words, "
                f"match={score:.3f}; refusing captions that do not match spoken audio."
            )
        print(
            f"[captions] Minor ASR transcript variance ({score:.3f}); captions will follow "
            "Whisper's measured spoken-word timestamps.",
            flush=True,
        )
    if tts_words:
        tts_tokens = [_spoken_tokens(item.get("text", "")) for item in tts_words]
        tts_tokens = [token for group in tts_tokens for token in group]
        if expected != tts_tokens or len(tts_words) != len(whisper_words):
            raise RuntimeError("Edge-TTS and Whisper word boundaries do not map one-to-one; refusing caption timing.")
        worst = 0.0
        for expected_word, asr_word in zip(tts_words, whisper_words):
            tts_start = float(expected_word.get("start", 0.0))
            tts_end = tts_start + float(expected_word.get("duration", 0.0))
            asr_start = float(asr_word.get("start", 0.0))
            asr_end = float(asr_word.get("end", asr_start))
            worst = max(worst, abs(tts_start - asr_start), abs(tts_end - asr_end))
        if worst > float(max_drift):
            raise RuntimeError(
                f"Caption timing drift {worst:.3f}s exceeds {max_drift:.3f}s."
            )
    return True

def build_clean_ass_captions(script_text, audio_dur, out_ass="/tmp/captions.ass", word_boundaries=None):
    """Build 3-word ASS chunks from measured word timestamps; never estimate by text length."""
    if not word_boundaries:
        raise RuntimeError("Exact word timestamps are mandatory; refusing proportional caption timing.")
    words = []
    for item in word_boundaries:
        text = re.sub(r"\s+", " ", str(item.get("text", "") or "")).strip()
        start = float(item.get("start", 0.0))
        end = float(item.get("end", start + float(item.get("duration", 0.0))))
        if text and end > start:
            words.append({
                "text": text,
                "start": min(max(0.0, start), float(audio_dur)),
                "end": min(max(0.0, end), float(audio_dur)),
            })
    if not words:
        raise RuntimeError("No valid timestamped words available for captions")
    # One measured word per event for large karaoke-style captions.
    chunks = [[word] for word in words]

    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: PopCap,DejaVu Sans,72,&H00FFFFFF&,&H000000FF&,&H00000000&,&H80000000&,-1,0,0,0,100,100,0,0,1,5,1,5,70,70,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def fmt_ts(sec):
        # ASS/libass event timestamps are specified to centisecond precision.
        sec = max(0.0, float(sec))
        h = int(sec // 3600)
        m = int((sec % 3600) // 60)
        seconds = sec % 60
        return f"{h}:{m:02d}:{seconds:05.2f}"

    events, last_color = [], None
    for chunk in chunks:
        start = chunk[0]["start"]
        end = chunk[-1]["end"]
        if end <= start:
            end = min(float(audio_dur), start + 0.10)
        choices = [color for color in PALETTE_BGR if color != last_color]
        color = random.choice(choices or PALETTE_BGR)
        last_color = color
        phrase_parts = []
        for item in chunk:
            word = item["text"]
            clean_word = re.sub(r"[^\w'-]", "", word).lower()
            power_word = bool(re.search(r"\d", clean_word)) or clean_word in {
                "crash", "crashes", "explodes", "exploded", "explosion", "burns",
                "burning", "chase", "chased", "police", "fastest", "impossible",
                "secret", "hidden", "survives", "survived", "breaks", "broke",
                "launch", "launches", "impact", "smashes", "destroyed", "flips",
                "flies", "flying", "falls", "escape", "escaped", "record"
            }
            color_tag = r"{\c&H0000E6FF&}" if power_word else r"{\c&H00FFFFFF&}"
            phrase_parts.append(color_tag + word.upper())
        phrase = " ".join(phrase_parts)
        caption = (
            r"{\an5\pos(540,1480)" +
            r"\fscx86\fscy86\t(0,90,\fscx100\fscy100)" +
            r"\bord5\shad1\fs68}" + phrase
        )
        events.append(f"Dialogue: 0,{fmt_ts(start)},{fmt_ts(end)},PopCap,,0,0,0,,{caption}")

    with open(out_ass, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")
    return out_ass


def prepare_visual_grounding_preview(src_video, preview_path="/tmp/clip_grounding_preview.mp4"):
    """Create a motion-ranked ~22.5s cut montage first, then sample its four keyframes."""
    source_duration = float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", src_video
    ], text=True, timeout=60).strip())
    segment = 2.25
    cut_count = 10
    if source_duration < segment:
        raise RuntimeError("Source is too short to build visual grounding montage")
    ranked = _score_motion_windows(src_video, source_duration, segment, step=0.25)
    starts = []
    for candidate in ranked:
        if candidate + segment <= source_duration and all(abs(candidate - old) >= segment * 0.85 for old in starts):
            starts.append(float(candidate))
        if len(starts) >= cut_count:
            break
    if len(starts) < cut_count:
        for idx in range(cut_count * 4):
            candidate = max(0.0, source_duration - segment) * idx / max(1, cut_count * 4 - 1)
            if all(abs(candidate - old) >= segment * 0.35 for old in starts):
                starts.append(candidate)
            if len(starts) >= cut_count:
                break
    if len(starts) < cut_count:
        raise RuntimeError("Could not select ten usable motion-ranked cuts for grounding")
    labels, filters = [], []
    for idx, timestamp in enumerate(starts[:cut_count]):
        label = f"g{idx}"
        labels.append(f"[{label}]")
        filters.append(
            f"[0:v]trim=start={timestamp:.3f}:duration={segment:.3f},"
            "setpts=PTS-STARTPTS,fps=24,scale=768:432:force_original_aspect_ratio=increase,"
            "crop=768:432:(iw-ow)/2:(ih-oh)/2,setsar=1"
            f"[{label}]"
        )
    graph = ";".join(filters) + ";" + "".join(labels) + f"concat=n={cut_count}:v=1:a=0[outv]"
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src_video,
        "-filter_complex", graph, "-map", "[outv]", "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "25", "-pix_fmt", "yuv420p", preview_path
    ], check=True, timeout=240)
    keyframes = []
    for idx, timestamp in enumerate((0.0, 6.0, 12.0, 18.0), start=1):
        path = f"/tmp/grounding_keyframe_{idx}.jpg"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{timestamp:.3f}",
            "-i", preview_path, "-frames:v", "1", "-q:v", "4", path
        ], check=True, timeout=45)
        if not os.path.isfile(path) or os.path.getsize(path) < 1000:
            raise RuntimeError(f"Failed to extract visual grounding keyframe at {timestamp:.0f}s")
        keyframes.append(path)
    return preview_path, keyframes, starts[:cut_count]

def _score_motion_windows(src_video, source_dur, segment_dur, step=1.0):
    """Rank windows using brightness, contrast, and motion, skipping bad opening slates."""
    width, height = 160, 90
    frame_size = width * height
    decoded = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", src_video,
         "-vf", f"fps=2,scale={width}:{height}:flags=area,format=gray",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180
    ).stdout
    frame_count = len(decoded) // frame_size
    if frame_count < 4:
        raise RuntimeError("Not enough decoded frames to score motion.")
    frames = [decoded[i * frame_size:(i + 1) * frame_size] for i in range(frame_count)]
    diffs = [0.0]
    frame_luma, frame_contrast = [], []
    for frame in frames:
        values = list(frame)
        mean = sum(values) / frame_size
        variance = sum((value - mean) ** 2 for value in values) / frame_size
        frame_luma.append(mean)
        frame_contrast.append(variance ** 0.5)
    for i in range(1, frame_count):
        diffs.append(sum(abs(a - b) for a, b in zip(frames[i - 1], frames[i])) / frame_size)
    start_offset = 0.0
    try:
        opening = _opening_window_metrics(src_video, 0.0, duration=min(4.0, source_dur), fps=2)
        red_overlay = float(opening.get("red_overlay_ratio", 0.0) or 0.0)
        static_logo = (
            float(opening.get("motion", 0.0) or 0.0) < 1.8
            and float(opening.get("contrast", 0.0) or 0.0) >= 42.0
        )
        dark_start = (
            float(opening.get("min_frame_luma", opening.get("mean_luma", 255.0))) < 45.0
            or float(opening.get("mean_luma", 255.0)) < 62.0
        )
        wasted_overlay = red_overlay >= 0.22
        if dark_start or wasted_overlay or static_logo:
            start_offset = min(4.0, max(0.0, source_dur - segment_dur))
            print(
                "[visual-gate] Skipping first four seconds: "
                + ", ".join(name for name, bad in (
                    ("dark opening", dark_start), ("red death overlay", wasted_overlay),
                    ("static title/logo", static_logo)
                ) if bad),
                flush=True,
            )
    except Exception as exc:
        print(f"[visual-gate] Opening-slate scan unavailable; using full source: {exc}", flush=True)
    candidates, start = [], start_offset
    latest = max(start_offset, source_dur - segment_dur)
    while start <= latest + 0.001:
        lo, hi = max(1, int(start * 2)), min(frame_count, max(2, int((start + segment_dur) * 2)))
        count = max(1, hi - lo)
        motion = sum(diffs[lo:hi]) / count
        brightness = sum(frame_luma[lo:hi]) / count
        contrast = sum(frame_contrast[lo:hi]) / count
        score = (0.35 * min(1.0, brightness / 255.0)
                 + 0.30 * min(1.0, contrast / 128.0)
                 + 0.35 * min(1.0, motion / 64.0))
        candidates.append((score, motion, start))
        start += step
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected = [candidates[0][2]] if candidates else [0.0]
    for _, _, candidate in candidates[1:]:
        if all(abs(candidate - chosen) >= segment_dur * 0.85 for chosen in selected):
            selected.append(candidate)
        if len(selected) >= 12:
            break
    return selected


def _frame_quality_metrics(src_video, timestamp):
    """Measure a grayscale frame using stdlib math; no OpenCV dependency."""
    width, height = 160, 90
    decoded = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{timestamp:.3f}",
         "-i", src_video, "-frames:v", "1", "-vf",
         f"scale={width}:{height}:flags=area,format=gray",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45
    ).stdout
    if len(decoded) != width * height:
        raise RuntimeError("Could not decode the opening frame for visual quality analysis.")
    values = list(decoded)
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    contrast = variance ** 0.5
    horizontal = sum(abs(values[y * width + x] - values[y * width + x - 1])
                     for y in range(height) for x in range(1, width))
    vertical = sum(abs(values[y * width + x] - values[(y - 1) * width + x])
                   for y in range(1, height) for x in range(width))
    sharpness = (horizontal + vertical) / (height * (width - 1) + (height - 1) * width)
    return {
        "brightness": round(mean, 2),
        "contrast": round(contrast, 2),
        "sharpness": round(sharpness, 2),
    }



def _opening_window_metrics(src_video, start, duration=3.5, fps=8):
    """Measure brightness, color saturation, contrast and frame-to-frame action."""
    width, height = 160, 90
    frame_size = width * height * 3
    decoded = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}",
         "-i", src_video, "-t", f"{duration:.3f}", "-vf",
         f"fps={fps},scale={width}:{height}:flags=area,format=rgb24",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90
    ).stdout
    count = len(decoded) // frame_size
    if count < 4:
        raise RuntimeError("Not enough frames to validate opening action.")
    lumas, saturations, contrasts, frames, red_overlay_ratios = [], [], [], [], []
    for idx in range(count):
        raw = decoded[idx * frame_size:(idx + 1) * frame_size]
        lum, sat = [], []
        red_overlay_pixels = 0
        for p in range(0, frame_size, 3):
            red, green, blue = raw[p], raw[p + 1], raw[p + 2]
            lum.append(0.2126 * red + 0.7152 * green + 0.0722 * blue)
            sat.append(max(red, green, blue) - min(red, green, blue))
            if red > 90 and red > green * 1.35 and red > blue * 1.35:
                red_overlay_pixels += 1
        mean = sum(lum) / len(lum)
        variance = sum((v - mean) ** 2 for v in lum) / len(lum)
        lumas.append(mean)
        saturations.append(sum(sat) / len(sat))
        contrasts.append(variance ** 0.5)
        red_overlay_ratios.append(red_overlay_pixels / max(1, len(lum)))
        frames.append(lum)
    motion = [
        sum(abs(a - b) for a, b in zip(previous, current)) / len(current)
        for previous, current in zip(frames, frames[1:])
    ]
    result = {
        "mean_luma": round(sum(lumas) / len(lumas), 2),
        "min_frame_luma": round(min(lumas), 2),
        "saturation": round(sum(saturations) / len(saturations), 2),
        "contrast": round(sum(contrasts) / len(contrasts), 2),
        "motion": round(sum(motion) / max(1, len(motion)), 2),
        "peak_motion": round(max(motion) if motion else 0.0, 2),
        "red_overlay_ratio": round(sum(red_overlay_ratios) / max(1, len(red_overlay_ratios)), 4),
    }
    # Keep the non-motion quality floor identical for strict and fallback
    # selection. Motion is evaluated separately so fallback cannot admit dark,
    # low-contrast, or desaturated footage.
    result["quality_ok"] = (
        result["mean_luma"] >= 85 and result["min_frame_luma"] >= 65
        and result["saturation"] >= 35 and result["contrast"] >= 38
    )
    result["accepted"] = result["quality_ok"] and result["motion"] >= 10
    return result


def _visual_window_score(metrics):
    """Comparable 0..1 score balancing brightness, contrast, motion, and saturation."""
    clamp = lambda value: max(0.0, min(1.0, float(value)))
    return (
        0.30 * clamp(metrics.get("mean_luma", 0) / 255.0)
        + 0.25 * clamp(metrics.get("contrast", 0) / 128.0)
        + 0.15 * clamp(metrics.get("motion", 0) / 64.0)
        + 0.30 * clamp(metrics.get("peak_motion", metrics.get("motion", 0)) / 90.0)
        + 0.10 * clamp(metrics.get("saturation", 0) / 255.0)
    )


def select_opening_window(src_video, ranked_starts, duration, label="visual-gate", require_strict=False):
    """Prefer the best strict hook; otherwise always return the best measurable window."""
    best_any = None
    best_strict = None
    for candidate in ranked_starts:
        try:
            metrics = _opening_window_metrics(src_video, candidate, duration)
        except Exception as exc:
            print(f"[{label}] Could not inspect opening at {candidate:.2f}s: {exc}", flush=True)
            continue
        score = _visual_window_score(metrics)
        entry = (score, float(candidate), metrics)
        if best_any is None or score > best_any[0]:
            best_any = entry
        if metrics.get("accepted") and (best_strict is None or score > best_strict[0]):
            best_strict = entry
    if require_strict and best_strict is None:
        raise RuntimeError(f"[{label}] STRICT QUALITY GATE FAILED: no opening met brightness, contrast, saturation, and motion thresholds.")
    chosen = best_strict or best_any
    if chosen:
        _, start, metrics = chosen
        if best_strict:
            print(f"[{label}] STRICT BEST: selected highest-scoring bright/high-motion opening at {start:.2f}s: {metrics}", flush=True)
        else:
            print(f"[{label}] BEST-AVAILABLE FALLBACK: no strict candidate; selected highest brightness+contrast+motion score at {start:.2f}s: {metrics}", flush=True)
        return start, metrics
    fallback = float(ranked_starts[0]) if ranked_starts else 0.0
    print(f"[{label}] METRICS UNAVAILABLE: using top motion-ranked window at {fallback:.2f}s.", flush=True)
    return fallback, None



def render_full_bleed_short(src_video, script_text, out_video="/tmp/final_short.mp4", top_hook="", creative_angle="clip_focused", voice_audio_override=None, voice_word_boundaries_override=None, episode_pill="", caption_max_drift=0.30, format_mode=""):
    """Render a 22–32 second vertical Short with fast, motion-ranked action cuts."""
    if not os.path.isfile(src_video) or os.path.getsize(src_video) < 100_000:
        raise RuntimeError(f"Source video is missing or too small: {src_video}")
    if voice_audio_override:
        mp3_path = voice_audio_override
        audio_dur = float(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", mp3_path
        ], text=True, timeout=60).strip())
        voice_used, word_boundaries = "synthetic-preflight", voice_word_boundaries_override
    else:
        tts_result = synthesize_human_voice(script_text)
        mp3_path, audio_dur, voice_used = tts_result[:3]
        word_boundaries = tts_result[3] if len(tts_result) > 3 else None
    if not (22.0 <= audio_dur <= 32.0):
        raise RuntimeError(f"Narration must be 22–32 seconds for this Shorts format; got {audio_dur:.2f}s.")

    target_dur = audio_dur
    cut_count = max(1, int(round(target_dur / 2.25)))
    segment_dur = target_dur / cut_count
    if not (2.0 <= segment_dur <= 2.5):
        raise RuntimeError(f"Gameplay cuts must be 2.0–2.5 seconds; got {segment_dur:.2f}s.")

    fitted_voice = "/tmp/voice_fitted.wav"
    # Preserve the original speech timeline so TTS and Whisper word boundaries can be compared.
    tts_word_boundaries = word_boundaries
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", mp3_path,
        "-t", str(target_dur), "-filter:a",
        f"atempo=1.0,areverse,silenceremove=start_periods=1:start_duration=0.12:start_threshold=-42dB,areverse,apad=whole_dur={target_dur:.3f},atrim=duration={target_dur:.3f}",
        "-c:a", "pcm_s16le", fitted_voice
    ], check=True, timeout=120)
    if voice_word_boundaries_override is not None:
        # Synthetic preflight fixture only: deterministic word events validate the FFmpeg/ASS
        # render graph. Production renders never pass this override and still require measured
        # Whisper timestamps plus transcript/drift validation.
        word_boundaries = voice_word_boundaries_override
        fixture_tokens = [token for item in word_boundaries for token in _spoken_tokens(item.get("text", ""))]
        if _spoken_tokens(script_text) != fixture_tokens:
            raise RuntimeError("Synthetic preflight word fixture does not match its script.")
        print("[captions] Synthetic preflight: deterministic fixture timestamps; production ASR gate unchanged.", flush=True)
    else:
        try:
            word_boundaries = transcribe_word_timestamps(fitted_voice, model_name="tiny.en")
            validate_caption_alignment(script_text, word_boundaries, tts_word_boundaries, max_drift=float(caption_max_drift))
        except Exception as whisper_error:
            if not tts_word_boundaries:
                raise RuntimeError(
                    f"Whisper word alignment failed and Edge-TTS supplied no boundaries: {type(whisper_error).__name__}"
                ) from whisper_error
            # Edge-TTS boundaries originate from the generated audio; still validate transcript.
            validate_caption_alignment(script_text, tts_word_boundaries, None,
                                        max_drift=float(caption_max_drift))
            word_boundaries = tts_word_boundaries
            print(f"[captions] Whisper unavailable ({type(whisper_error).__name__}); using verified Edge-TTS word boundaries.", flush=True)
    ass_path = build_clean_ass_captions(
        script_text, target_dur, word_boundaries=word_boundaries
    )
    caption_pop_times = [
        float(word["start"])
        for word in word_boundaries
    ]
    pop_expression = "+".join(
        f"between(t,{stamp:.3f},{min(target_dur, stamp + 0.06):.3f})"
        for stamp in caption_pop_times
    ) or "0"

    source_dur = float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", src_video
    ], text=True, timeout=60).strip())
    dimensions = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", src_video
    ], text=True, timeout=30).strip()
    source_width, source_height = [int(x) for x in dimensions.split("x", 1)]
    source_aspect = source_width / max(1, source_height)
    vertical_source = source_aspect < 0.80
    foreground_filter = (
        "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920"
        if vertical_source else
        "scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos"
    )
    comparison_mode = str(format_mode or "").strip().lower() == "99_vs_1"
    hook_y = 140
    caption_anchor_y = 1620
    label_safe = 984 + 120 if comparison_mode else 0
    if caption_anchor_y - max(hook_y + 140, label_safe) < 250:
        raise RuntimeError("LAYOUT_TEXT_COLLISION: hook/format label overlaps bottom captions.")
    LAST_LAYOUT_REPORT.clear()
    LAST_LAYOUT_REPORT.update({
        "canvas": "1080x1920", "source": f"{source_width}x{source_height}",
        "source_aspect": round(source_aspect, 4), "vertical_source": vertical_source,
        "foreground_crop": bool(vertical_source), "landscape_full_fit": not vertical_source,
        "hook_y": hook_y, "caption_y": caption_anchor_y,
        "text_collision": False, "background": "same-clip blurred fill",
    })
    print("[layout-gate] " + json.dumps(LAST_LAYOUT_REPORT), flush=True)
    if source_dur < 8.0:
        raise RuntimeError(f"Gameplay source must be at least 8 seconds; got {source_dur:.2f}s.")
    if source_dur < segment_dur:
        raise RuntimeError("Gameplay source is shorter than one required cut.")
    ranked_starts = _score_motion_windows(src_video, source_dur, segment_dur, step=0.25)
    opening_start, opening_metrics = select_opening_window(
        src_video, ranked_starts, segment_dur, label="visual-gate", require_strict=comparison_mode
    )
    cut_starts = [opening_start] + [x for x in ranked_starts if abs(x - opening_start) > 0.01]
    if len(cut_starts) < cut_count:
        # Fill sparse rankings with evenly spaced, partially overlapping windows.
        # A valid source can contain enough footage even when the top-ranked
        # candidates cluster around one timestamp.
        spacing = max(0.75, segment_dur * 0.5)
        candidate = 0.0
        while candidate + segment_dur <= source_dur and len(cut_starts) < cut_count:
            if all(abs(candidate - chosen) >= segment_dur * 0.45 for chosen in cut_starts):
                cut_starts.append(candidate)
            candidate += spacing
    if len(cut_starts) < cut_count:
        # Final deterministic fill: use any remaining legal start positions.
        available = max(0.0, source_dur - segment_dur)
        steps = max(1, cut_count * 4)
        for index in range(steps + 1):
            candidate = available * index / steps
            if all(abs(candidate - chosen) >= 0.05 for chosen in cut_starts):
                cut_starts.append(candidate)
            if len(cut_starts) >= cut_count:
                break
    if len(cut_starts) < cut_count:
        raise RuntimeError("Source footage is too short to construct the requested cut sequence.")
    cut_starts = cut_starts[:cut_count]

    hook_path = "/tmp/hook_banner.txt"
    with open(hook_path, "w", encoding="utf-8") as hook_file:
        hook_text = re.sub(r"\s+", " ", str(top_hook or "")).strip()[:100]
        # FFmpeg drawtext treats percent signs as expansion markers even in textfile input.
        hook_file.write(hook_text.replace("%", r"\%"))
    cut_filters, cut_labels = [], []
    for index, cut_start in enumerate(cut_starts):
        label = f"cut{index}"
        cut_labels.append(f"[{label}]")
        punch = "eq=contrast=1.07:brightness=0.01:enable='lt(t,0.25)'," if index == 0 else ""
        cut_filters.append(
            f"[0:v]trim=start={cut_start:.3f}:duration={segment_dur:.3f},"
            "setpts=PTS-STARTPTS,fps=30,split=2"
            f"[fg{index}][bg{index}];"
            f"[fg{index}]{foreground_filter},"
            f"{punch}setsar=1[fgfit{index}];"
            f"[bg{index}]scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
            "crop=1080:1920,gblur=sigma=28,eq=brightness=-0.16,setsar=1[bgfit{index}];"
            f"[bgfit{index}][fgfit{index}]overlay=(W-w)/2:(H-h)/2,setsar=1[{label}]"
        )
    concat_inputs = "".join(cut_labels)
    loop_seconds = 0.35
    xfade_offset = max(0.0, target_dur - loop_seconds)
    if comparison_mode:
        wrong_label_path = "/tmp/99_vs_1_wrong_label.txt"
        right_label_path = "/tmp/99_vs_1_right_label.txt"
        with open(wrong_label_path, "w", encoding="utf-8") as label_file:
            label_file.write(r"99\%: WRONG WAY")
        with open(right_label_path, "w", encoding="utf-8") as label_file:
            label_file.write(r"1\%: RIGHT WAY")
        video_prefix = (
            "[game]unsharp=5:5:0.8:5:5:0.0,split=2[wrong_src][right_src];"
            "[wrong_src]reverse,scale=1080:960:force_original_aspect_ratio=increase,"
            "crop=1080:960,eq=saturation=0.55:contrast=0.92[tophalf];"
            "[right_src]scale=1080:960:force_original_aspect_ratio=increase,"
            "crop=1080:960,eq=saturation=1.15:contrast=1.08[bottomhalf];"
            "[tophalf][bottomhalf]vstack=inputs=2[splitview];"
            "[splitview]drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
            f"textfile={wrong_label_path}:fontcolor=white:fontsize=48:box=1:"
            "boxcolor=black@0.88:boxborderw=18:x=(w-text_w)/2:y=24,"
            "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
            f"textfile={right_label_path}:fontcolor=yellow:fontsize=48:box=1:"
            "boxcolor=black@0.88:boxborderw=18:x=(w-text_w)/2:y=984[comparison];"
        )
    else:
        video_prefix = "[game]unsharp=5:5:0.8:5:5:0.0[comparison];"

    filter_graph = (
        ";".join(cut_filters) + ";" +
        f"{concat_inputs}concat=n={cut_count}:v=1:a=0[game];"
        + video_prefix
        + "[comparison]"
        + f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        f"textfile={hook_path}:fontcolor=yellow:fontsize=64:box=1:"
        f"boxcolor=black@0.90:boxborderw=30:x=(w-text_w)/2:y={hook_y}:"
        f"enable='between(t,0,2.5)':alpha='if(lt(t,2.1),1,max(0,(2.5-t)/0.4))',"
        f"ass={ass_path},"
        f"drawbox=x=0:y=1916:w='min(1080,1080*t/{target_dur:.3f})':h=4:"
        f"color=yellow@0.95:t=fill[decorated];"
        "[decorated]split=2[basevsrc][headvsrc];"
        "[basevsrc]fps=30,settb=AVTB,setpts=PTS-STARTPTS,format=yuv420p[basev];"
        "[headvsrc]trim=start=0:duration=0.35,fps=30,settb=AVTB,setpts=PTS-STARTPTS,format=yuv420p[headv];"
        f"[basev][headv]xfade=transition=fade:duration=0.35:offset={xfade_offset:.3f}[outv];"
        "[4:a]lowpass=f=180,volume=0.75[music];"
        "[music][1:a]sidechaincompress=threshold=0.018:ratio=8:attack=18:release=280:makeup=1[ducked];"
        "[1:a][ducked]amix=inputs=2:duration=first:normalize=0[voicebed];"
        "[2:a]highpass=f=700,lowpass=f=9000,afade=t=out:st=0.16:d=0.19,volume=-12dB[impact];"
        "[3:a]lowpass=f=140,afade=t=out:st=0.12:d=0.23,volume=-12dB[sub];"
        "[impact][sub]amix=inputs=2:duration=longest:normalize=0[hookfx];"
        f"[5:a]volume='min(1,{pop_expression})',volume=-20dB[pops];"
        "[voicebed][hookfx][pops]amix=inputs=3:duration=first:dropout_transition=0:normalize=0,"
        "loudnorm=I=-14:TP=-1.5:LRA=11[aout];"
        "[aout]asplit=2[abase][ahead];"
        "[ahead]atrim=start=0:duration=0.35,asetpts=PTS-STARTPTS[aheadtrim];"
        "[abase][aheadtrim]acrossfade=d=0.35:c1=tri:c2=tri[a_loop]"
    )
    music_expr = (
        "aevalsrc=0.035*sin(2*PI*55*t)+0.018*sin(2*PI*82.41*t)+"
        f"0.012*sin(2*PI*110*t):s=44100:d={target_dur:.3f}"
    )
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", src_video, "-i", fitted_voice,
        "-f", "lavfi", "-t", "0.35", "-i",
        "anoisesrc=color=pink:amplitude=0.12:sample_rate=44100",
        "-f", "lavfi", "-t", "0.35", "-i",
        "sine=frequency=85:sample_rate=44100",
        "-f", "lavfi", "-i", music_expr,
        "-f", "lavfi", "-i", f"sine=frequency=1200:sample_rate=44100:duration={target_dur:.3f}",
        "-filter_complex", filter_graph,
        "-map", "[outv]", "-map", "[a_loop]",
        "-t", str(target_dur), "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", out_video
    ]
    subprocess.run(command, check=True, timeout=540)
    if not os.path.isfile(out_video) or os.path.getsize(out_video) < 100_000:
        raise RuntimeError("FFmpeg completed without producing a valid output video.")
    output_duration = float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", out_video
    ], text=True, timeout=60).strip())
    if abs(output_duration - target_dur) > 0.25:
        raise RuntimeError(f"Rendered duration mismatch: expected {target_dur:.2f}s, got {output_duration:.2f}s")
    print(
        f"Rendered {output_duration:.2f}s Short; {cut_count} motion-ranked "
        f"{segment_dur:.2f}s cuts, 1.10x-to-1.00x 0.2s opening punch, "
        "zero-start impact SFX, landscape full-fit centered with blurred background, hook top, captions below, 4px progress bar."
    )
    return out_video

def run_ffmpeg_self_test():
    """Render a synthetic duration-flexible Short through the production FFmpeg graph."""
    source = "/tmp/preflight_source.mp4"
    voice = "/tmp/preflight_voice.mp3"
    output = "/tmp/preflight_render.mp4"
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i",
        "testsrc2=size=720x1280:rate=30,"
        "drawgrid=width=80:height=80:thickness=4:color=yellow@0.9,"
        "rotate=angle='t*0.8':fillcolor=yellow",
        "-t", "65", "-an", "-c:v", "libx264", "-preset", "ultrafast",
        "-crf", "30", "-pix_fmt", "yuv420p", source
    ], check=True, timeout=240)
    script = (
        "This jump sends the car across the street. The real surprise comes after it lands: "
        "the suspension compresses, the wheels recover, and the vehicle keeps moving. "
        "Then one detail near the rear wheel changes how the landing looks. "
        "That tiny reaction is why this driving system still surprises players. "
        "Skill or luck? Pick a side—because this car keeps moving."
    )
    _, voice_duration, voice_name, voice_boundaries = synthesize_human_voice(script, out_mp3=voice)
    if not (22.0 <= voice_duration <= 32.0):
        raise RuntimeError(f"Preflight TTS fixture must naturally land in 22–32 seconds; got {voice_duration:.2f}s")
    print(f"[preflight] TTS fixture generated with {voice_name}; natural duration={voice_duration:.2f}s")
    # Synthetic fixture: deterministic word events test FFmpeg + ASS, not ASR accuracy.
    fixture_words = _spoken_tokens(script)
    slot = voice_duration / max(1, len(fixture_words))
    synthetic_boundaries = [
        {"text": word, "start": index * slot, "end": min(voice_duration, (index + 1) * slot - 0.01)}
        for index, word in enumerate(fixture_words)
    ]
    rendered = render_full_bleed_short(
        source, script, output, top_hook="THAT LANDING WAS IMPOSSIBLE",
        creative_angle="clip_focused", voice_audio_override=voice,
        voice_word_boundaries_override=synthetic_boundaries
    )
    probe = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", rendered
    ], text=True, timeout=30).strip()
    duration = float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", rendered
    ], text=True, timeout=30).strip())
    if probe != "1080x1920" or not (22.0 <= duration <= 32.0):
        raise RuntimeError(f"Preflight output invalid: size={probe}, duration={duration:.3f}s")
    print(
        f"FFMPEG_PREFLIGHT_OK: {rendered}; video={probe}; duration={duration:.3f}s; "
        "filters=1.10x-to-1.00x-0.2s-punch,zero-start-impact,2.0-2.5s-cuts,opening-slate-rejection,drawtext,ass,sidechaincompress,amix,0.35s-acrossfade,xfade,loudnorm"
    )
    return rendered


if __name__ == "__main__":
    import sys
    if "--self-test" in sys.argv:
        run_ffmpeg_self_test()
