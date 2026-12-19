"""Portable supervised temporal MLP for budgeted lecture keyframe prediction.

The label is a new instructional state worth retaining, supplied by a training
manifest independently of the features. The application only needs NumPy.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

DEFAULT_MODEL = Path(__file__).with_name("weights") / "knowledge_gain_v1.json"
FEATURES = (
    "visual", "local", "instant", "instant_local", "audio", "knowledge",
    "uncertainty", "audio_present", "ocr_novelty", "ocr_present", "semantic", "semantic_present",
    "previous_distance", "next_distance", "past_distance", "future_distance",
    "local_persistence", "recent_repeat", "long_repeat", "ink", "ink_change",
)


def feature_matrix(candidates: list[dict], layouts: list[np.ndarray]) -> np.ndarray:
    layout = np.asarray(layouts, dtype=np.float32)
    n = len(layout)
    if not n:
        return np.empty((0, len(FEATURES)), dtype=np.float32)
    positions = np.arange(n)
    distance = lambda other: np.minimum(1, np.abs(layout - layout[np.clip(other, 0, n - 1)]).mean(axis=1) * 6)
    previous, following = distance(positions - 1), distance(positions + 1)
    past, future = distance(positions - 3), distance(positions + 3)
    recent_repeat = np.ones(n, dtype=np.float32)
    long_repeat = np.ones(n, dtype=np.float32)
    for i in range(n):
        if i >= 3:
            recent_repeat[i] = min(1, np.abs(layout[max(0, i - 12):i - 1] - layout[i]).mean(axis=1).min() * 6)
        if i >= 12:
            prior = np.unique(np.r_[np.arange(0, i - 2, max(1, i // 64)), np.arange(max(0, i - 12), i - 2)])
            long_repeat[i] = min(1, np.abs(layout[prior] - layout[i]).mean(axis=1).min() * 6)
    ink = np.clip(layout.std(axis=1) * 3, 0, 1)
    matrix = []
    for i, row in enumerate(candidates):
        matrix.append([
            row.get("visual", 0), row.get("local", 0), row.get("instant", 0), row.get("instant_local", 0),
            row.get("audio", 0), row.get("knowledge", 0), row.get("uncertainty", 0), float(row.get("audio_present", False)),
            row.get("ocr_novelty", 0), float("ocr_novelty" in row), row.get("semantic", 0), float("semantic" in row),
            previous[i], following[i], past[i], future[i], min(past[i], 1 - future[i]),
            recent_repeat[i], long_repeat[i], ink[i], abs(ink[i] - ink[max(0, i - 1)]),
        ])
    return np.asarray(matrix, dtype=np.float32)


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -30, 30)))


def _forward(x, weights):
    w1, b1, w2, b2, w3, b3 = weights
    h1 = np.maximum(0, x @ w1 + b1)
    h2 = np.maximum(0, h1 @ w2 + b2)
    return h1, h2, sigmoid((h2 @ w3 + b3).reshape(-1))


def train(x: np.ndarray, y: np.ndarray, validation: tuple[np.ndarray, np.ndarray], seed: int = 21, epochs: int = 150):
    """Weighted BCE + Adam, validation loss selects checkpoint; deterministic split is caller-owned."""
    rng = np.random.default_rng(seed)
    mean = x.mean(axis=0)
    std = np.maximum(x.std(axis=0), 0.08)
    train_x = (x - mean) / std
    val_x, val_y = validation
    val_x = (val_x - mean) / std
    weights = [rng.normal(0, np.sqrt(2 / len(FEATURES)), (len(FEATURES), 32)), np.zeros(32),
               rng.normal(0, np.sqrt(2 / 32), (32, 16)), np.zeros(16),
               rng.normal(0, np.sqrt(2 / 16), (16, 1)), np.zeros(1)]
    weights = [value.astype(np.float32) for value in weights]
    m = [np.zeros_like(value) for value in weights]
    v = [np.zeros_like(value) for value in weights]
    positive = min(8.0, max(1.0, float((len(y) - y.sum()) / max(y.sum(), 1))))
    best = (float("inf"), None, 0)
    iteration = 0
    for epoch in range(epochs):
        for indices in np.array_split(rng.permutation(len(y)), max(1, len(y) // 256)):
            a, b = train_x[indices], y[indices]
            h1, h2, p = _forward(a, weights)
            d = ((p - b) * np.where(b > 0.5, positive, 1) / len(b))[:, None]
            d2 = (d @ weights[4].T) * (h2 > 0)
            d1 = (d2 @ weights[2].T) * (h1 > 0)
            grads = [a.T @ d1, d1.sum(axis=0), h1.T @ d2, d2.sum(axis=0), h2.T @ d, d.sum(axis=0)]
            iteration += 1
            for i, g in enumerate(grads):
                m[i] = 0.9 * m[i] + 0.1 * g
                v[i] = 0.999 * v[i] + 0.001 * g * g
                weights[i] -= 0.002 * (m[i] / (1 - 0.9 ** iteration)) / (np.sqrt(v[i] / (1 - 0.999 ** iteration)) + 1e-8)
        p = _forward(val_x, weights)[2]
        loss = float(np.mean(-np.where(val_y > 0.5, positive, 1) * (val_y * np.log(p + 1e-7) + (1 - val_y) * np.log(1 - p + 1e-7))))
        if loss < best[0]:
            best = (loss, [value.copy() for value in weights], epoch + 1)
    active = x.std(axis=0) > 1e-6
    return {"version": 1, "features": list(FEATURES), "mean": mean.tolist(), "std": std.tolist(), "active": active.tolist(),
            "weights": [value.tolist() for value in best[1]], "validation_loss": best[0], "epoch": best[2], "seed": seed}


@lru_cache(maxsize=4)
def _load(path: str, modified: int):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") != 1 or data.get("features") != list(FEATURES):
        raise ValueError("知识增益模型版本或特征不兼容")
    mean, std = np.asarray(data["mean"], dtype=np.float32), np.asarray(data["std"], dtype=np.float32)
    weights = [np.asarray(value, dtype=np.float32) for value in data["weights"]]
    expected = [(len(FEATURES), 32), (32,), (32, 16), (16,), (16, 1), (1,)]
    if mean.shape != (len(FEATURES),) or std.shape != mean.shape or np.any(std <= 0) or [w.shape for w in weights] != expected or not all(np.isfinite(w).all() for w in [mean, std, *weights]):
        raise ValueError("知识增益模型权重无效")
    active = np.asarray(data.get("active", [True] * len(FEATURES)), dtype=bool)
    if active.shape != mean.shape:
        raise ValueError("知识增益模型特征掩码无效")
    return mean, std, weights, active


def predict(candidates, layouts) -> np.ndarray | None:
    if os.environ.get("VIDEO_GAIN_MODE", "learned").lower() == "rules":
        return None
    path = Path(os.environ.get("VIDEO_GAIN_MODEL", str(DEFAULT_MODEL)))
    if not path.is_file():
        return None
    mean, std, weights, active = _load(str(path.resolve()), path.stat().st_mtime_ns)
    normalized = (feature_matrix(candidates, layouts) - mean) / std
    normalized[:, ~active] = 0
    return _forward(normalized, weights)[2]
