# -*- coding: utf-8 -*-
"""离线、可复现的文字向量表示。

默认不依赖任何预训练权重、本机模型目录或网络请求：
用字符 2/3-gram 的确定性哈希生成 4096 维向量，再做 L2 归一化。
它与 BM25 的字面检索互补，适合课程证据中的中文术语、英文缩写和公式片段。
需要更强语义表示时，可在检索层替换本模块的 embed_text/embed_texts 接口，
不影响证据、引用和离线降级链路。
"""
from __future__ import annotations

import hashlib
import re
import threading
from collections import OrderedDict

import numpy as np

DIMENSION = 4096
BACKEND = "hash-char-ngram-v1"
_CACHE_LIMIT = 8192
_CACHE: OrderedDict[str, np.ndarray] = OrderedDict()
_CACHE_LOCK = threading.Lock()


def _clean(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").lower())


def _cache_key(text: str) -> str:
    return hashlib.sha1(f"{BACKEND}:{text}".encode("utf-8")).hexdigest()


def _hash_vector(text: str) -> np.ndarray:
    cleaned = _clean(text)
    vector = np.zeros(DIMENSION, dtype=np.float32)
    if len(cleaned) >= 2:
        for size, weight in ((2, 1.0), (3, 1.2)):
            if len(cleaned) < size:
                continue
            for index in range(len(cleaned) - size + 1):
                gram = cleaned[index : index + size]
                digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
                value = int.from_bytes(digest, "little")
                slot = value % DIMENSION
                vector[slot] += weight if (value >> 63) & 1 else -weight
    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector /= norm
    return vector


def embed_text(text: str) -> np.ndarray:
    """返回 L2 归一化向量；相同文本在进程内缓存。"""
    cleaned = _clean(text)
    if not cleaned:
        return np.zeros(DIMENSION, dtype=np.float32)
    key = _cache_key(cleaned)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached is not None:
            _CACHE.move_to_end(key)
            return cached
    vector = _hash_vector(cleaned)
    with _CACHE_LOCK:
        _CACHE[key] = vector
        while len(_CACHE) > _CACHE_LIMIT:
            _CACHE.popitem(last=False)
    return vector


def embed_texts(texts: list[str]) -> list[np.ndarray]:
    return [embed_text(text) for text in texts]


def similarities(query: str, texts: list[str]) -> list[float]:
    """余弦相似度（向量已归一化，直接点积）。"""
    query_vector = embed_text(query)
    if not np.any(query_vector):
        return [0.0 for _ in texts]
    return [float(np.dot(query_vector, embed_text(text))) for text in texts]


def backend_name() -> str:
    return BACKEND


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()
