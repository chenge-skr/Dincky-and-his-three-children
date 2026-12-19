"""Install the exact public ONNX snapshots used by the video specialists."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

MODELS = [
    ('breezedeus/pix2text-mfr', 'bea257edb2653f2ae413b084f2ac0e8299d08df0', 'pix2text-mfr',
     ['encoder_model.onnx', 'decoder_model.onnx', 'config.json', 'generation_config.json', 'preprocessor_config.json', 'tokenizer.json', 'tokenizer_config.json', 'special_tokens_map.json'],
     {'encoder_model.onnx': 'bd8d5c322792e9ec45793af5569e9748f82a3d728a9e00213dbfc56c1486f37d', 'decoder_model.onnx': 'fd0f92d7a012f3dae41e1ac79421aea0ea888b5a66cb3f9a004e424f82f3daed', 'tokenizer.json': '3e2ab757277d22639bec28c9d7972e352d3d1dba223051fa674002dc5ab64df3'}),
    ('breezedeus/pix2text-mfd', 'fc3797af79391c32ed0d56f8b5f437b5a49271be', 'pix2text-mfd',
     ['mfd-v20240618.onnx', 'config.yaml'], {'mfd-v20240618.onnx': '51a8854743b17ae654729af8db82a630c1ccfa06debf4856c8b28055f87d02c1'}),
    ('Xenova/deplot', '62fa7a7f6c75212d05e47bfa9ada053024bfbd7f', 'deplot-onnx',
     ['onnx/encoder_model_quantized.onnx', 'onnx/decoder_model_quantized.onnx', 'config.json', 'generation_config.json', 'preprocessor_config.json', 'tokenizer.json', 'tokenizer_config.json', 'special_tokens_map.json'],
     {'onnx/encoder_model_quantized.onnx': '45d3257355bf0006f5d10e6c1ee16017b7e6b55c0c4431bd68c269840b283731', 'onnx/decoder_model_quantized.onnx': '241fb7fa328512e227a3a4239985f7b7d1511edd6ea596599f269b51f9e881a6'}),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', default=None, help='Optional Hugging Face mirror URL')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    if args.endpoint:
        os.environ['HF_ENDPOINT'] = args.endpoint
    os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
    from huggingface_hub import snapshot_download

    for repo, revision, directory, files, checksums in MODELS:
        target = ROOT / 'data' / 'models' / directory
        if not args.verify_only:
            snapshot_download(repo, revision=revision, local_dir=target, allow_patterns=files, max_workers=2)
        for name in files:
            if not (target / name).is_file():
                raise FileNotFoundError(target / name)
        for name, expected in checksums.items():
            with (target / name).open('rb') as handle:
                actual = hashlib.file_digest(handle, 'sha256').hexdigest()
            if actual != expected:
                raise ValueError(f'Checksum mismatch: {target / name}')
        print(f'{repo} {revision[:12]}: verified {len(checksums)} weights/tokenizer files')


if __name__ == '__main__':
    main()
