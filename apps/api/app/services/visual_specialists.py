"""Local CPU ONNX specialists: Pix2Text MFD/MFR and quantized DePlot."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from threading import RLock

import numpy as np
from PIL import Image, ImageOps

from ..core.config import DATA_DIR

_LOCKS = {name: RLock() for name in ('detector', 'formula', 'chart')}


def model_path(name: str) -> Path | None:
    defaults = {'detector': ('VIDEO_FORMULA_DETECTOR', 'pix2text-mfd'), 'formula': ('VIDEO_FORMULA_MODEL', 'pix2text-mfr'), 'chart': ('VIDEO_CHART_MODEL', 'deplot-onnx')}
    key, folder = defaults[name]
    configured = os.environ.get(key)
    if configured == '':
        return None
    path = Path(configured) if configured else DATA_DIR / 'models' / folder
    if not path.is_dir():
        return None
    expected = {'detector': ('mfd-v20240618.onnx',), 'formula': ('encoder_model.onnx', 'decoder_model.onnx', 'tokenizer.json', 'generation_config.json', 'preprocessor_config.json'),
                'chart': ('onnx/encoder_model_quantized.onnx', 'onnx/decoder_model_quantized.onnx', 'tokenizer.json', 'config.json', 'preprocessor_config.json')}[name]
    return path.resolve() if all((path / file).is_file() for file in expected) else None


def available() -> dict:
    try:
        import onnxruntime  # noqa: F401
    except (ImportError, OSError):
        return {key: False for key in _LOCKS}
    return {key: bool(model_path(key)) for key in _LOCKS}


def _session(path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = max(1, min(4, int(os.environ.get('VIDEO_SPECIALIST_THREADS', '2'))))
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])


@lru_cache(maxsize=2)
def _detector(path):
    return _session(Path(path) / 'mfd-v20240618.onnx')


def detect_formulas(image, path=None, threshold=0.35):
    """YOLOv8 native center/size output, letterbox and class-independent NMS."""
    path = Path(path) if path else model_path('detector')
    if path is None:
        return []
    size = 768
    rgb = image.convert('RGB')
    scale = min(size / rgb.width, size / rgb.height)
    resized = rgb.resize((max(1, round(rgb.width * scale)), max(1, round(rgb.height * scale))), Image.Resampling.BILINEAR)
    x, y = (size - resized.width) // 2, (size - resized.height) // 2
    canvas = Image.new('RGB', (size, size), (114, 114, 114))
    canvas.paste(resized, (x, y))
    tensor = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[None] / 255
    with _LOCKS['detector']:
        output = _detector(str(path)).run(None, {'images': tensor})[0][0].T
    if output.ndim != 2 or output.shape[1] != 6:
        raise ValueError('unexpected MFD model output')
    rows = []
    for row in output[np.max(output[:, 4:], axis=1) >= threshold]:
        cx, cy, w, h = row[:4]
        bbox = [max(0.0, min(1.0, float((cx - w/2 - x) / (scale * rgb.width)))), max(0.0, min(1.0, float((cy - h/2 - y) / (scale * rgb.height)))),
                max(0.0, min(1.0, float((cx + w/2 - x) / (scale * rgb.width)))), max(0.0, min(1.0, float((cy + h/2 - y) / (scale * rgb.height))))]
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            continue
        rows.append({'bbox': bbox, 'confidence': float(np.max(row[4:])), 'class': 'isolated' if int(np.argmax(row[4:])) == 1 else 'embedded'})
    selected = []
    for row in sorted(rows, key=lambda value: -value['confidence']):
        if all(overlap(row['bbox'], other['bbox']) < 0.55 for other in selected):
            selected.append(row)
    return selected[:30]


def overlap(a, b):
    area = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    total = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - area
    return area / max(total, 1e-8)


def crop_region(image, box, padding=0.035):
    w, h = image.size
    dx, dy = (box[2]-box[0])*padding, (box[3]-box[1])*padding
    return image.crop((max(0, int((box[0]-dx)*w)), max(0, int((box[1]-dy)*h)), min(w, int(np.ceil((box[2]+dx)*w))), min(h, int(np.ceil((box[3]+dy)*h)))))


@lru_cache(maxsize=2)
def _formula(path):
    from tokenizers import Tokenizer

    p = Path(path)
    return (_session(p/'encoder_model.onnx'), _session(p/'decoder_model.onnx'), Tokenizer.from_file(str(p/'tokenizer.json')),
            json.loads((p/'generation_config.json').read_text(encoding='utf-8')), json.loads((p/'preprocessor_config.json').read_text(encoding='utf-8')))


def _decode(decoder, inputs, config, max_tokens, stop_repetition=True):
    start, eos = int(config['decoder_start_token_id']), config['eos_token_id']
    eos = {int(value) for value in eos} if isinstance(eos, list) else {int(eos)}
    ids = [start]
    confidences = []
    uses_attention_mask = any(item.name == 'decoder_attention_mask' for item in decoder.get_inputs())
    for _ in range(max_tokens):
        feed = {**inputs, 'input_ids': np.asarray([ids], dtype=np.int64)}
        if uses_attention_mask:
            feed['decoder_attention_mask'] = np.ones((1, len(ids)), dtype=np.int64)
        logits = decoder.run(['logits'], feed)[0][0, -1].astype(np.float64)
        logits -= logits.max()
        index = int(np.argmax(logits))
        if index in eos:
            return ids[1:], float(np.exp(np.mean(np.log(np.maximum(confidences, 1e-8))))) if confidences else 0.0, True
        confidences.append(float(1 / np.exp(logits).sum()))
        ids.append(index)
        if stop_repetition and len(ids) > 16 and ids[-6:] == ids[-12:-6] == ids[-18:-12]:
            break
    return ids[1:], float(np.exp(np.mean(np.log(np.maximum(confidences, 1e-8))))) if confidences else 0.0, False


@lru_cache(maxsize=96)
def _recognize_formula_cached(path, pixels, width, height):
    image = Image.frombytes('RGB', (width, height), pixels)
    encoder, decoder, tokenizer, config, prep = _formula(path)
    size = prep.get('size', {'height': 384, 'width': 384})
    # Blackboard formulas benefit from white-background normalization without
    # changing shape or rearranging tokens.
    corners = np.asarray(image)[[0, 0, -1, -1], [0, -1, 0, -1]]
    if float(np.median(corners)) < 100:
        image = ImageOps.invert(image)
    image = image.resize((size['width'], size['height']), Image.Resampling.BICUBIC)
    raw = np.asarray(image, dtype=np.float32) * prep.get('rescale_factor', 1/255)
    raw = (raw - np.asarray(prep['image_mean'], dtype=np.float32)) / np.asarray(prep['image_std'], dtype=np.float32)
    hidden = encoder.run(None, {'pixel_values': raw.transpose(2, 0, 1)[None]})[0]
    ids, confidence, complete = _decode(decoder, {'encoder_hidden_states': hidden}, config, min(256, max(16, int(os.environ.get('VIDEO_FORMULA_MAX_TOKENS', '160')))))
    return {'latex': tokenizer.decode(ids, skip_special_tokens=True).strip(), 'token_confidence': confidence, 'complete': complete, 'model': 'pix2text-mfr'}


def recognize_formula(image, path=None):
    path = Path(path) if path else model_path('formula')
    if path is None:
        return None
    image = image.convert('RGB')
    image.thumbnail((1280, 800), Image.Resampling.LANCZOS)
    with _LOCKS['formula']:
        return _recognize_formula_cached(str(path), image.tobytes(), image.width, image.height)


@lru_cache(maxsize=2)
def _chart(path):
    from transformers import Pix2StructProcessor

    p = Path(path)
    config = json.loads((p/'config.json').read_text(encoding='utf-8'))
    generation = json.loads((p/'generation_config.json').read_text(encoding='utf-8')) if (p/'generation_config.json').is_file() else {}
    return (_session(p/'onnx'/'encoder_model_quantized.onnx'), _session(p/'onnx'/'decoder_model_quantized.onnx'),
            Pix2StructProcessor.from_pretrained(str(p), local_files_only=True), {**config, **generation})


@lru_cache(maxsize=32)
def _recognize_chart_cached(path, pixels, width, height):
    image = Image.frombytes('RGB', (width, height), pixels)
    encoder, decoder, processor, config = _chart(path)
    from PIL import ImageFont
    font_path = os.environ.get('VIDEO_CHART_FONT')
    if not font_path:
        for name in ('arial.ttf', 'DejaVuSans.ttf', 'LiberationSans-Regular.ttf'):
            try:
                font_path = str(ImageFont.truetype(name, 20).path)
                break
            except OSError:
                continue
    if not font_path:
        raise RuntimeError('DePlot needs a local font (VIDEO_CHART_FONT)')
    shape = next(item.shape for item in encoder.get_inputs() if item.name == 'flattened_patches')
    patches = shape[1] if isinstance(shape[1], int) else 2048
    # Render the standard prompt with a local font. This avoids the upstream
    # image processor's implicit remote Arial download during inference.
    image_processor = processor.image_processor
    header = image_processor.render_header(np.asarray(image).transpose(2, 0, 1), 'Generate underlying data table of the figure below:', font_path=font_path)
    inputs = image_processor(images=Image.fromarray(header.transpose(1, 2, 0)), is_vqa=False, return_tensors='np', max_patches=patches)
    encoder_inputs = {item.name: np.asarray(inputs[item.name], dtype=np.float32 if item.type == 'tensor(float)' else np.int64) for item in encoder.get_inputs()}
    hidden = encoder.run(None, encoder_inputs)[0]
    decoder_inputs = {}
    for item in decoder.get_inputs():
        if item.name == 'encoder_hidden_states':
            decoder_inputs[item.name] = hidden
        elif item.name in {'encoder_attention_mask', 'attention_mask'}:
            decoder_inputs[item.name] = np.asarray(inputs['attention_mask'], dtype=np.float32 if item.type == 'tensor(float)' else np.int64)
        elif item.name not in {'input_ids', 'decoder_attention_mask'}:
            raise ValueError(f'Unsupported DePlot decoder input {item.name}')
    ids, confidence, complete = _decode(decoder, decoder_inputs, config, min(256, max(16, int(os.environ.get('VIDEO_CHART_MAX_TOKENS', '192')))), stop_repetition=False)
    return {'table': processor.decode(ids, skip_special_tokens=True).strip(), 'token_confidence': confidence, 'complete': complete, 'model': 'deplot-int8'}


def recognize_chart(image, path=None):
    path = Path(path) if path else model_path('chart')
    if path is None:
        return None
    image = image.convert('RGB')
    image.thumbnail((1280, 800), Image.Resampling.LANCZOS)
    with _LOCKS['chart']:
        return _recognize_chart_cached(str(path), image.tobytes(), image.width, image.height)
