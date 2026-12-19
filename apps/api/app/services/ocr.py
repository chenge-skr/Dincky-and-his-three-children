# -*- coding: utf-8 -*-
"""可选 OCR 适配层。

没有 OCR 引擎时不报错、不伪造文字或坐标，直接返回空结果；
安装 RapidOCR 或 pytesseract 后自动启用。这里只负责把图片转成
``{"text", "bbox", "confidence"}``（bbox 为图片像素坐标），由调用方
映射到 PPT 形状/PDF 页面坐标。
"""
from __future__ import annotations

import os
from io import BytesIO
from threading import RLock

OCR_LANG = "chi_sim+eng"
_RAPID_ENGINE = None
_RAPID_V3_ENGINE = None
_OCR_LOCK = RLock()


def _pil_image(image):
    from PIL import Image

    if hasattr(image, "convert") and hasattr(image, "size"):
        return image.convert("RGB")
    if isinstance(image, (bytes, bytearray)):
        return Image.open(BytesIO(image)).convert("RGB")
    return Image.open(image).convert("RGB")


def _rapidocr_available() -> bool:
    try:
        import numpy  # noqa: F401
        import rapidocr_onnxruntime  # noqa: F401

        return True
    except Exception:  # noqa: BLE001
        return False


def _pytesseract_available() -> bool:
    try:
        import pytesseract  # noqa: F401

        return True
    except Exception:  # noqa: BLE001
        return False


def _rapidocr_v3_available() -> bool:
    try:
        import rapidocr  # noqa: F401
        import onnxruntime  # noqa: F401

        return True
    except Exception:
        return False


def selected_engine() -> str | None:
    """返回当前可用的 OCR 引擎名；显式设置 OCR_ENGINE=none 可关闭。"""
    forced = os.environ.get("OCR_ENGINE", "").strip().lower()
    if forced in {"none", "off", "0", "false"}:
        return None
    if forced:
        if forced in {"rapidocr", "rapidocr_v3", "pytesseract"} and _available(forced):
            return forced
        return None
    for candidate in ("rapidocr", "rapidocr_v3", "pytesseract"):
        if _available(candidate):
            return candidate
    return None


def _available(name: str) -> bool:
    if name == "rapidocr":
        return _rapidocr_available()
    if name == "rapidocr_v3":
        return _rapidocr_v3_available()
    if name == "pytesseract":
        return _pytesseract_available()
    return False


def _box_bbox(box) -> list[float] | None:
    """RapidOCR 的四点框或 [x0,y0,x1,y1] 统一成 bbox。"""
    if not isinstance(box, (list, tuple)) or not box:
        return None
    if len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
        values = [float(v) for v in box]
        return [min(values[0], values[2]), min(values[1], values[3]), max(values[0], values[2]), max(values[1], values[3])]
    xs: list[float] = []
    ys: list[float] = []
    for point in box:
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            xs.append(float(point[0]))
            ys.append(float(point[1]))
    if not xs or not ys:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def _rapidocr_lines(image) -> list[dict]:
    global _RAPID_ENGINE
    from rapidocr_onnxruntime import RapidOCR

    if _RAPID_ENGINE is None:
        _RAPID_ENGINE = RapidOCR()
    pil = _pil_image(image)
    try:
        import numpy as np

        payload = np.array(pil)
    except Exception:  # noqa: BLE001
        payload = pil
    result = _RAPID_ENGINE(payload)
    if isinstance(result, tuple):
        result = result[0]
    lines: list[dict] = []
    for item in result or []:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        text = str(item[1] or "").strip()
        if len(text) < 2:
            continue
        bbox = _box_bbox(item[0])
        confidence = None
        if len(item) > 2:
            try:
                confidence = float(item[2])
            except (TypeError, ValueError):
                confidence = None
        lines.append({"text": text, "bbox": bbox, "confidence": confidence})
    return lines


def _rapidocr_v3_lines(image) -> list[dict]:
    global _RAPID_V3_ENGINE
    from rapidocr import RapidOCR
    import numpy as np

    if _RAPID_V3_ENGINE is None:
        # Default OCR models are bundled with the package. Cap ONNX threads
        # so a long video does not monopolize the API machine.
        _RAPID_V3_ENGINE = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": 2,
                                            "EngineConfig.onnxruntime.inter_op_num_threads": 2})
    result = _RAPID_V3_ENGINE(np.asarray(_pil_image(image))[:, :, ::-1].copy())
    boxes = getattr(result, "boxes", None)
    texts = getattr(result, "txts", None)
    scores = getattr(result, "scores", None)
    if boxes is None or texts is None or scores is None:
        return []
    return [{"text": str(text).strip(), "bbox": _box_bbox(np.asarray(box).tolist()), "confidence": float(score)}
            for box, text, score in zip(boxes, texts, scores) if str(text).strip()]


def recognize_cell(image) -> dict | None:
    """Recognize an already geometrically separated cell without text detection."""
    if selected_engine() != 'rapidocr_v3':
        rows = ocr_image(image).get('lines') or []
        return rows[0] if len(rows) == 1 else None
    import numpy as np
    from rapidocr import RapidOCR

    global _RAPID_V3_ENGINE
    with _OCR_LOCK:
        if _RAPID_V3_ENGINE is None:
            _RAPID_V3_ENGINE = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": 2, "EngineConfig.onnxruntime.inter_op_num_threads": 2})
        result = _RAPID_V3_ENGINE(np.asarray(_pil_image(image))[:, :, ::-1].copy(), use_det=False, use_cls=False, use_rec=True)
    texts, scores = getattr(result, 'txts', None), getattr(result, 'scores', None)
    if texts and scores and len(texts) == 1:
        return {'text': str(texts[0]).strip(), 'confidence': float(scores[0])}
    return None


def _pytesseract_lines(image) -> list[dict]:
    import pytesseract
    from pytesseract import Output

    pil = _pil_image(image)
    lang = os.environ.get("OCR_LANG", OCR_LANG)
    try:
        data = pytesseract.image_to_data(pil, output_type=Output.DICT, lang=lang)
    except Exception:  # noqa: BLE001
        # 只有 eng 语言包时仍然可用。
        data = pytesseract.image_to_data(pil, output_type=Output.DICT, lang="eng")
    grouped: dict[tuple[int, int, int], dict] = {}
    count = len(data.get("text", []))
    for i in range(count):
        text = (data["text"][i] or "").strip()
        if not text:
            continue
        key = (
            int(data.get("block_num", [0] * count)[i]),
            int(data.get("par_num", [0] * count)[i]),
            int(data.get("line_num", [0] * count)[i]),
        )
        left = float(data.get("left", [0] * count)[i])
        top = float(data.get("top", [0] * count)[i])
        width = float(data.get("width", [0] * count)[i])
        height = float(data.get("height", [0] * count)[i])
        try:
            confidence = float(data.get("conf", ["-1"] * count)[i])
        except (TypeError, ValueError):
            confidence = -1.0
        entry = grouped.setdefault(
            key,
            {"texts": [], "bbox": None, "confidence": []},
        )
        entry["texts"].append(text)
        if confidence >= 0:
            entry["confidence"].append(confidence / 100.0)
        box = [left, top, left + width, top + height]
        current = entry["bbox"]
        entry["bbox"] = box if current is None else [
            min(current[0], box[0]),
            min(current[1], box[1]),
            max(current[2], box[2]),
            max(current[3], box[3]),
        ]
    lines: list[dict] = []
    for entry in grouped.values():
        text = " ".join(entry["texts"]).strip()
        if len(text) < 2:
            continue
        confidences = entry["confidence"]
        lines.append(
            {
                "text": text,
                "bbox": entry["bbox"],
                "confidence": round(sum(confidences) / len(confidences), 4) if confidences else None,
            }
        )
    return lines


def ocr_image(image) -> dict:
    """识别图片中的文字。

    返回 ``{"engine": 引擎名|None, "lines": [...]}``；任何异常都降级为空。
    没有可定位 bbox 的行保留 ``bbox=None``，调用方不得补造坐标。
    """
    engine = selected_engine()
    if engine is None:
        return {"engine": None, "lines": []}
    try:
        with _OCR_LOCK:
            if engine == "rapidocr":
                lines = _rapidocr_lines(image)
            elif engine == "rapidocr_v3":
                lines = _rapidocr_v3_lines(image)
            elif engine == "pytesseract":
                lines = _pytesseract_lines(image)
            else:
                lines = []
    except Exception:  # noqa: BLE001
        return {"engine": None, "lines": []}
    return {"engine": engine, "lines": lines}
