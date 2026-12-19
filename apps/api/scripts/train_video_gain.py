"""Train and evaluate knowledge gain on reproducible, independently labelled slides.

Training/validation/test lectures use disjoint seeds and subject families. Only
the held-out movies are encoded into actual MP4s for the primary comparison.
No internet, LLM, OCR checkpoint or GPU is required for the reproducible run.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API))
from app.services import knowledge_gain as gain, video_index as video

TOPICS = {
    "train": ["matrix rank", "binary tree", "electric field", "conditional probability", "derivative", "sorting", "wave motion", "network layer", "entropy", "linear map", "signal energy", "Bayes theorem"],
    "val": ["graph degree", "heat transfer", "vector space", "normal distribution", "Fourier series", "data cache", "flow velocity", "momentum", "integral", "logical implication", "random walk", "matrix norm"],
    "test": ["optical diffraction", "gradient descent", "complex numbers", "magnetic flux", "recurrence relation", "sampling theorem", "function limit", "convolution", "reflection", "joint density", "rotation", "oscillation"],
}


def lecture(seed: int, split: str):
    rng = np.random.default_rng(seed)
    colors = [(248, 248, 240), (228, 242, 248), (35, 45, 65), (246, 231, 216)]
    background = colors[int(rng.integers(len(colors)))]
    foreground = (235, 235, 235) if sum(background) < 400 else (24, 36, 45)
    accent = (70, 155, 190) if sum(background) < 400 else (30, 100, 145)
    font = ImageFont.load_default(size=12)
    small = ImageFont.load_default(size=10)
    topics = list(rng.permutation(TOPICS[split]))[:int(rng.integers(7, 11))]
    frames, cues, events = [], [], []
    history = []

    def card(title, body, variant, reveal=False):
        image = Image.new("RGB", (256, 144), background)
        d = ImageDraw.Draw(image)
        if variant % 3 == 0:
            d.rectangle((0, 0, 255, 22), fill=accent)
            d.text((11, 5), title, fill="white", font=font)
        else:
            d.text((11, 8), title, fill=foreground, font=font)
            d.line((11, 26, 245, 26), fill=accent, width=2)
        for line_num, line in enumerate(body):
            d.text((12, 35 + line_num * 15), line, fill=foreground, font=small)
        if reveal:
            d.rectangle((138, 81, 239, 129), outline=accent, width=1)
            d.text((144, 96), f"result = {variant + 2}", fill=foreground, font=small)
        if variant % 2:
            d.line((164, 74, 184, 55, 204, 72, 234, 49), fill=accent, width=2)
        return np.asarray(image).copy()

    def append(image, seconds, caption=None, useful=False):
        start = len(frames)
        for second in range(seconds):
            frame = image.copy()
            # A laser pointer moves independently of knowledge changes.
            if rng.random() < 0.4:
                x, y = rng.integers(8, 245), rng.integers(35, 135)
                frame[y:y + 3, x:x + 3] = (255, 35, 35)
            frames.append(frame)
        if useful:
            events.append((start * 1000, len(frames) * 1000))
        if caption:
            cues.append({"start": start * 1000, "end": (len(frames) * 1000) - 100, "text": caption})

    for i, topic in enumerate(topics):
        if i and rng.random() < 0.65:
            # Non-teaching transitions, interruption cards and prior slide recap.
            distraction = Image.new("RGB", (256, 144), tuple(int(v) for v in rng.integers(12, 244, 3)))
            dd = ImageDraw.Draw(distraction)
            dd.text((38, 56), "Break / please wait" if i % 2 else "Next section", fill=(255, 255, 255), font=font)
            append(np.asarray(distraction), int(rng.integers(1, 4)), "please wait for the next page" if i % 3 == 0 else None)
        if history and rng.random() < 0.4:
            append(history[int(rng.integers(len(history)))], int(rng.integers(2, 5)), "as we already discussed")
        body = [f"Definition: {topic}", f"x = {i + 2} * y + {seed % 7}", "Apply the relation to an example"]
        first = card(topic, body, i + seed)
        caption = f"{topic}: definition and formula, therefore apply the relation" if rng.random() < 0.78 else None
        append(first, int(rng.integers(3, 10)), caption, useful=True)
        history.append(first)
        if rng.random() < 0.42:
            second = card(topic, body, i + seed, reveal=True)
            append(second, int(rng.integers(3, 6)), f"{topic} example result is {i + 2}" if caption else None, useful=True)
            history.append(second)
    return np.asarray(frames), cues, events


def features(frames, cues, events, *, pilots=False):
    candidates, layouts = video.describe_frames(frames, 1000, len(frames) * 1000)
    if pilots:
        video.enrich_pilots(frames, candidates)
    video.score_candidates(candidates, cues, 1000)
    # The positive window has an independent pedagogical annotation at its start.
    labels = np.asarray([any(start <= row["t"] < min(end, start + 2000) for start, end in events) for row in candidates], dtype=np.float32)
    return gain.feature_matrix(candidates, layouts), labels


def corpus(seeds, split, pilot_seeds=()):
    rows = []
    for seed in seeds:
        rows.append(features(*lecture(seed, split), pilots=seed in pilot_seeds))
        if seed in pilot_seeds:
            print(f"model pilot on {split} lecture {seed}", flush=True)
    return np.concatenate([r[0] for r in rows]), np.concatenate([r[1] for r in rows])


def encode(frames, cues, path: Path):
    def timestamp(t):
        return f"{t // 3600000:02d}:{t // 60000 % 60:02d}:{t // 1000 % 60:02d},{t % 1000:03d}"
    srt = path.with_suffix(".srt")
    srt.write_text("\n\n".join(f"{i + 1}\n{timestamp(row['start'])} --> {timestamp(row['end'])}\n{row['text']}" for i, row in enumerate(cues)), encoding="utf-8")
    command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "256x144", "-r", "1", "-i", "pipe:0"]
    if cues:
        command += ["-i", str(srt), "-map", "0:v", "-map", "1:s", "-c:s", "mov_text"]
    # Repeat each annotated second at 5 fps so half-second refinements resolve
    # to distinct real frames, keeping the actual budget identical across methods.
    command += ["-vf", "fps=5", "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(command, input=frames.tobytes(), capture_output=True, check=True, timeout=60)


def measure(points, events):
    covered = sum(any(start <= t < end for t in points) for start, end in events)
    boundary = sum(any(start <= t < min(end, start + 2000) for t in points) for start, end in events)
    useful = sum(any(start <= t < end for start, end in events) for t in points)
    return {"events": len(events), "covered": covered, "boundary": boundary, "useful": useful, "selected": len(points)}


def compare(path, events, budgets):
    info = video.probe(path)
    candidates, layouts, step = video.scan_video(path, info["duration_ms"])
    cues, _, _ = video.audio_track(path, info)
    video.score_candidates(candidates, cues, step)
    if not video.apply_learned_scores(candidates, layouts):
        raise RuntimeError("checkpoint was not loaded")
    decoded = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", str(path)], capture_output=True, check=True, timeout=90)
    pts = np.asarray([round(float(row["best_effort_timestamp_time"]) * 1000) for row in json.loads(decoded.stdout)["frames"] if row.get("best_effort_timestamp_time") is not None])
    pts = np.unique(pts - pts[0])

    def actual_points(points):
        indices = np.searchsorted(pts, points)
        return sorted({int(pts[i]) for i in indices if i < len(pts)})
    result = {}
    for desired in budgets:
        budget = min(desired, len(candidates))
        uniform = [candidates[i]["t"] for i in np.linspace(0, len(candidates) - 1, budget).round().astype(int)]
        plans = {"uniform": uniform, **{name: list(video.plan_sampling(candidates, layouts, budget, info["duration_ms"], step, learned=(name == "learned"))) for name in ("rules", "learned")}}
        result[str(desired)] = {name: measure(actual_points(points), events) for name, points in plans.items()}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", type=Path, default=gain.DEFAULT_MODEL)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--pilots", action="store_true", help="use locally configured OCR/CLIP on a bounded training/validation subset, then also test full pilot on repository video")
    parser.add_argument("--evaluate-only", action="store_true", help="reuse the existing checkpoint and run evaluation only")
    args = parser.parse_args()
    # Keep explicit local configurations for the optional supervised pilot subset.
    if not args.pilots:
        os.environ["VIDEO_CLIP_MODEL"] = ""
        os.environ["OCR_ENGINE"] = "none"
    for key in ("VIDEO_ASR_MODEL", "VIDEO_VIDEOMAE_MODEL"):
        os.environ[key] = ""
    os.environ["VIDEO_GAIN_MODE"] = "learned"
    # Reproduce the original trained-head experiment unless explicitly
    # enabling the newer visual-structure feedback for an ablation.
    os.environ.setdefault("VIDEO_STRUCTURE_PILOT", "0")
    os.environ["VIDEO_GAIN_MODEL"] = str(args.checkpoint.resolve())
    start = time.perf_counter()
    if args.evaluate_only:
        model = json.loads(args.checkpoint.read_text(encoding="utf-8"))
        training_seconds = model.get("training_seconds")
        if training_seconds is None and args.report.is_file():
            training_seconds = json.loads(args.report.read_text(encoding="utf-8")).get("training_seconds")
    else:
        pilot_train = (0, 5, 10, 15, 20, 25) if args.pilots else ()
        pilot_val = (100, 106) if args.pilots else ()
        x, y = corpus(range(36), "train", pilot_train)
        validation = corpus(range(100, 110), "val", pilot_val)
        model = gain.train(x, y, validation)
        model["training"] = {"train_lectures": 36, "validation_lectures": 10, "train_frames": len(y), "positives": int(y.sum()), "validation_frames": len(validation[1]), "pilot_train_lectures": len(pilot_train), "pilot_validation_lectures": len(pilot_val), "label": "first two seconds of independently scripted novel teaching state"}
        training_seconds = round(time.perf_counter() - start, 2)
        model["training_seconds"] = training_seconds
        args.checkpoint.parent.mkdir(parents=True, exist_ok=True)
        args.checkpoint.write_text(json.dumps(model, separators=(",", ":")), encoding="utf-8")
    pilot_config = {key: os.environ.get(key) for key in ("VIDEO_CLIP_MODEL", "OCR_ENGINE")}
    os.environ["VIDEO_CLIP_MODEL"] = ""
    os.environ["OCR_ENGINE"] = "none"
    movies = []
    with tempfile.TemporaryDirectory(prefix="knowledge-gain-") as folder:
        for seed in range(200, 212):
            frames, cues, events = lecture(seed, "test")
            path = Path(folder) / f"lecture-{seed}.mp4"
            encode(frames, cues, path)
            movies.append({"seed": seed, "duration_seconds": len(frames), "results": compare(path, events, (6, 10, 14))})
            print(f"held-out decoded lecture {seed}", flush=True)
    aggregate = {}
    for budget in ("6", "10", "14"):
        aggregate[budget] = {}
        for method in ("uniform", "rules", "learned"):
            sums = {key: sum(movie["results"][budget][method][key] for movie in movies) for key in ("events", "covered", "boundary", "useful", "selected")}
            aggregate[budget][method] = {**sums, "event_recall": round(sums["covered"] / sums["events"], 4), "boundary_recall": round(sums["boundary"] / sums["events"], 4), "useful_frame_precision": round(sums["useful"] / sums["selected"], 4)}
    actual = API.parent / "web" / "public" / "videos" / "probability-lecture.mp4"
    starts = [0, 12000, 30000, 52000, 66000, 82000, 101000, 118000, 136000, 152000, 170000, 188000, 210000]
    real_result = compare(actual, list(zip(starts, starts[1:])), (6, 12)) if actual.exists() else None
    full_real = None
    full_pilot_movies = []
    if args.pilots and actual.exists():
        for key, value in pilot_config.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        full_real = compare(actual, list(zip(starts, starts[1:])), (6, 12))
        with tempfile.TemporaryDirectory(prefix="knowledge-gain-pilots-") as folder:
            for seed in (200, 205, 210):
                frames, cues, events = lecture(seed, "test")
                path = Path(folder) / f"lecture-{seed}.mp4"
                encode(frames, cues, path)
                full_pilot_movies.append({"seed": seed, "results": compare(path, events, (10,))})
                print(f"held-out full pilot lecture {seed}", flush=True)
    report = {"training": model["training"], "training_seconds": training_seconds, "validation_loss": model["validation_loss"], "epoch": model["epoch"], "held_out_synthetic_movies": movies, "aggregate": aggregate, "repository_lecture": real_result, "repository_lecture_with_pilots": full_real, "held_out_with_pilots": full_pilot_movies, "limitations": "Synthetic held-out slides are an independent controlled experiment, not a real-world classroom dataset. The repository sample is a single fixed slide lecture. OCR/CLIP/VideoMAE disabled for equal portable comparison; optional pilots are separately reported."}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"training": report["training"], "time": training_seconds, "aggregate": aggregate, "repository": real_result}, indent=2))


if __name__ == "__main__":
    main()
