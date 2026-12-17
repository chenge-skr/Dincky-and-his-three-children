"""Local, on-demand video encoders. No implicit checkpoint downloads."""
from __future__ import annotations

import os
import json
import math
import subprocess
from functools import lru_cache
from pathlib import Path
from threading import RLock

import numpy as np
from PIL import Image, ImageOps
from ..core.config import DATA_DIR

_LOCK = RLock()
_ASR_LOCK = RLock()


def unit(vector):
    values = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(values))
    return values / norm if norm > 1e-8 else values


def configured_path(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        try:
            config = json.loads((DATA_DIR / "video-models.json").read_text(encoding="utf-8"))
            value = config.get(name, "")
        except (OSError, ValueError):
            value = ""
    value = str(value or "").strip()
    return str(Path(value).resolve()) if value and Path(value).exists() else None


@lru_cache(maxsize=2)
def _clip(path: str):
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    if Path(path).is_file():
        # Load the official OpenAI TorchScript archive weights without requiring
        # torchvision or executing its originally CUDA-specific graph.
        archive = torch.jit.load(path, map_location="cpu")
        state = {key: value.detach().to(device=device, dtype=torch.float32)
                 for key, value in archive.state_dict().items() if key.startswith("visual.")}
        if "visual.proj" not in state or "visual.conv1.weight" not in state:
            raise ValueError("VIDEO_CLIP_MODEL must be a ViT-based OpenAI CLIP checkpoint")
        return state, None, device, "openai_weights"
    from transformers import CLIPModel, CLIPProcessor

    model = CLIPModel.from_pretrained(path, local_files_only=True).eval().to(device)
    return model, CLIPProcessor.from_pretrained(path, local_files_only=True), device, "hf"


def _openai_image_features(images, weights, device):
    import torch
    import torch.nn.functional as F

    channels, _, patch, _ = weights["visual.conv1.weight"].shape
    grid = round((len(weights["visual.positional_embedding"]) - 1) ** 0.5)
    resolution = grid * patch
    pixels = np.stack([np.asarray(ImageOps.fit(image.convert("RGB"), (resolution, resolution), Image.Resampling.BICUBIC), dtype=np.float32) / 255 for image in images])
    values = torch.from_numpy(pixels).to(device).permute(0, 3, 1, 2)
    mean = values.new_tensor([0.48145466, 0.4578275, 0.40821073]).view(1, 3, 1, 1)
    std = values.new_tensor([0.26862954, 0.26130258, 0.27577711]).view(1, 3, 1, 1)
    x = F.conv2d((values - mean) / std, weights["visual.conv1.weight"], stride=patch).flatten(2).transpose(1, 2)
    cls = weights["visual.class_embedding"].reshape(1, 1, channels).expand(len(images), 1, channels)
    x = torch.cat((cls, x), dim=1) + weights["visual.positional_embedding"]

    def norm(y, prefix):
        return F.layer_norm(y, (channels,), weights[prefix + ".weight"], weights[prefix + ".bias"])

    def linear(y, prefix):
        return F.linear(y, weights[prefix + ".weight"], weights.get(prefix + ".bias"))

    x = norm(x, "visual.ln_pre")
    layers = len([key for key in weights if key.endswith("attn.in_proj_weight")])
    heads = channels // 64
    for index in range(layers):
        prefix = f"visual.transformer.resblocks.{index}"
        qkv = F.linear(norm(x, prefix + ".ln_1"), weights[prefix + ".attn.in_proj_weight"], weights[prefix + ".attn.in_proj_bias"])
        q, k, v = qkv.reshape(len(images), x.shape[1], 3, heads, 64).permute(2, 0, 3, 1, 4)
        context = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape_as(x)
        x = x + linear(context, prefix + ".attn.out_proj")
        hidden = linear(norm(x, prefix + ".ln_2"), prefix + ".mlp.c_fc")
        x = x + linear(hidden * torch.sigmoid(1.702 * hidden), prefix + ".mlp.c_proj")
    return norm(x[:, 0], "visual.ln_post") @ weights["visual.proj"]


def encode_visual(images):
    path = configured_path("VIDEO_CLIP_MODEL")
    if not path or not images:
        return None
    import torch

    with _LOCK, torch.inference_mode():
        model, processor, device, kind = _clip(path)
        results = []
        batch_size = 4 if device == "cuda" else 1
        for offset in range(0, len(images), batch_size):
            batch = images[offset : offset + batch_size]
            if kind == "openai_weights":
                values = _openai_image_features(batch, model, device)
            else:
                inputs = processor(images=batch, return_tensors="pt")
                values = model.get_image_features(pixel_values=inputs["pixel_values"].to(device))
                if not isinstance(values, torch.Tensor):
                    values = values.pooler_output
            results.extend(unit(row) for row in values.float().cpu().numpy())
        return results


def encode_query(text: str):
    path = configured_path("VIDEO_CLIP_MODEL")
    if not path or not text:
        return None
    import torch

    with _LOCK, torch.inference_mode():
        model, processor, device, kind = _clip(path)
        if kind == "openai_weights":
            # The official archive's visual weights are loaded above. A local
            # HF CLIP directory also includes the tokenizer/text encoder.
            return None
        else:
            inputs = processor(text=[text], truncation=True, return_tensors="pt")
            values = model.get_text_features(**{key: value.to(device) for key, value in inputs.items()})
            if not isinstance(values, torch.Tensor):
                values = values.pooler_output
        return unit(values.float().cpu().numpy()[0])


@lru_cache(maxsize=1)
def _videomae(path: str):
    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if Path(path).is_file():
        raw = torch.load(path, map_location="cpu", weights_only=True)
        state = {key.removeprefix("encoder."): value.to(device=device, dtype=torch.float32)
                 for key, value in raw.get("model", raw).items() if key.startswith("encoder.")}
        if "patch_embed.proj.weight" not in state:
            raise ValueError("Expected an official VideoMAE pretraining checkpoint")
        return state, None, device
    from transformers import VideoMAEImageProcessor, VideoMAEModel

    model = VideoMAEModel.from_pretrained(path, local_files_only=True).eval().to(device)
    return model, VideoMAEImageProcessor.from_pretrained(path, local_files_only=True), device


def _official_videomae_features(images, weights, device):
    """Inference-only encoder for the official VideoMAE base .pth layout."""
    import torch
    import torch.nn.functional as F

    count = 16
    indices = np.linspace(0, len(images) - 1, count).round().astype(int)
    pixels = np.stack([np.asarray(ImageOps.fit(images[index], (224, 224), Image.Resampling.BICUBIC), dtype=np.float32) / 255 for index in indices])
    values = torch.from_numpy(pixels).to(device).permute(3, 0, 1, 2).unsqueeze(0)
    mean = values.new_tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1, 1)
    std = values.new_tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1, 1)
    patch = weights["patch_embed.proj.weight"]
    channels = patch.shape[0]
    x = F.conv3d((values - mean) / std, patch, weights["patch_embed.proj.bias"], stride=patch.shape[2:]).flatten(2).transpose(1, 2)
    positions = torch.arange(x.shape[1], device=device).float().unsqueeze(1)
    frequencies = 10000 ** (-2 * (torch.arange(channels, device=device) // 2).float() / channels)
    angles = positions * frequencies
    angles[:, 0::2] = angles[:, 0::2].sin()
    angles[:, 1::2] = angles[:, 1::2].cos()
    x = x + angles.unsqueeze(0)

    def norm(y, prefix):
        return F.layer_norm(y, (channels,), weights[prefix + ".weight"], weights[prefix + ".bias"], 1e-6)

    def linear(y, prefix):
        return F.linear(y, weights[prefix + ".weight"], weights.get(prefix + ".bias"))

    layers = len([key for key in weights if key.endswith("attn.qkv.weight")])
    heads = channels // 64
    for index in range(layers):
        prefix = f"blocks.{index}"
        q_bias = weights[prefix + ".attn.q_bias"]
        v_bias = weights[prefix + ".attn.v_bias"]
        bias = torch.cat((q_bias, torch.zeros_like(q_bias), v_bias))
        qkv = F.linear(norm(x, prefix + ".norm1"), weights[prefix + ".attn.qkv.weight"], bias)
        q, k, v = qkv.reshape(1, x.shape[1], 3, heads, 64).permute(2, 0, 3, 1, 4)
        context = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape_as(x)
        x = x + linear(context, prefix + ".attn.proj")
        x = x + linear(F.gelu(linear(norm(x, prefix + ".norm2"), prefix + ".mlp.fc1")), prefix + ".mlp.fc2")
    return norm(x, "norm").mean(dim=1)


def encode_dynamic(images):
    path = configured_path("VIDEO_VIDEOMAE_MODEL")
    if not path or not images:
        return None
    import torch

    with _LOCK, torch.inference_mode():
        model, processor, device = _videomae(path)
        if processor is None:
            return unit(_official_videomae_features(images, model, device).float().cpu().numpy()[0])
        count = int(model.config.num_frames)
        # The caller samples a contiguous clip. Resampling adapts it to the
        # model's input length while retaining chronological order.
        indices = np.linspace(0, len(images) - 1, count).round().astype(int)
        values = processor([images[index] for index in indices], return_tensors="pt")["pixel_values"]
        hidden = model(pixel_values=values.to(device)).last_hidden_state
        return unit(hidden.mean(dim=1).float().cpu().numpy()[0])


@lru_cache(maxsize=1)
def _whisper(path: str):
    from faster_whisper import WhisperModel

    return WhisperModel(path, device="cpu", compute_type="int8", local_files_only=True, cpu_threads=4)


def transcribe(path: Path, duration_ms: int | None = None):
    model_path = configured_path("VIDEO_ASR_MODEL")
    if not model_path:
        return None
    if duration_ms is None:
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                               capture_output=True, check=True, timeout=20)
        duration_ms = round(float(probe.stdout) * 1000)
    if duration_ms <= 0:
        return []
    # Decode to mono PCM through the existing FFmpeg dependency. This avoids
    # PyAV version-dependent input APIs and bounds memory for hour-long lectures.
    chunk_ms = 300_000
    overlap_ms = 1500
    with _ASR_LOCK:
        model = _whisper(model_path)
        rows = []
        language = os.environ.get("VIDEO_ASR_LANGUAGE", "").strip() or None
        for start in range(0, duration_ms, chunk_ms):
            offset = max(0, start - overlap_ms)
            end = min(duration_ms, start + chunk_ms + overlap_ms)
            decoded = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(offset / 1000), "-i", str(path), "-t", str((end - offset) / 1000), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"], capture_output=True, check=True, timeout=120)
            waveform = np.frombuffer(decoded.stdout, dtype="<f4").copy()
            if not len(waveform):
                continue
            segments, info = model.transcribe(waveform, vad_filter=True, beam_size=3, language=language)
            if language is None and getattr(info, "language_probability", 0) > 0.75:
                language = info.language
            for item in segments:
                first = offset + round(item.start * 1000)
                last = min(duration_ms, offset + round(item.end * 1000))
                midpoint = (first + last) / 2
                if item.text.strip() and first < last and start <= midpoint < min(duration_ms, start + chunk_ms):
                    logprob = getattr(item, "avg_logprob", None)
                    confidence = min(1.0, math.exp(float(logprob))) if logprob is not None and math.isfinite(float(logprob)) else None
                    rows.append({"start": first, "end": last, "text": item.text.strip(), "confidence": confidence})
        return rows
