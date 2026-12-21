"""Convert a HuggingFace Whisper model to CTranslate2 format for fast faster-whisper inference.

Default usage (from repo root):
    backend\\.venv\\Scripts\\python.exe backend\\scripts\\convert_to_ct2.py

This converts `tarteel-ai/whisper-base-ar-quran` to `backend/models/whisper-base-ar-quran-ct2`
using `int8` quantization, cutting CPU inference latency significantly vs PyTorch Transformers.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = "tarteel-ai/whisper-base-ar-quran"
DEFAULT_OUTPUT = BACKEND_DIR / "models" / "whisper-base-ar-quran-ct2"
COPY_FILES = ("preprocessor_config.json",)


def ensure_tokenizer_json(model_id: str, output_dir: Path) -> None:
    """Ensure tokenizer.json exists in output_dir (faster-whisper requires it).

    Models like tarteel-ai/whisper-base-ar-quran ship vocab.json + merges.txt
    without a pre-built tokenizer.json, so we generate it via WhisperTokenizerFast.
    """
    target = output_dir / "tokenizer.json"
    if target.is_file():
        return

    print("Generating tokenizer.json from WhisperTokenizerFast ...")
    from transformers import WhisperTokenizerFast

    try:
        tokenizer = WhisperTokenizerFast.from_pretrained(model_id, local_files_only=True)
    except Exception:
        tokenizer = WhisperTokenizerFast.from_pretrained(model_id)

    tokenizer.save_pretrained(str(output_dir))
    if not target.is_file():
        raise RuntimeError(f"Failed to generate {target}")


def find_converter_executable() -> str:
    """Locate ct2-transformers-converter next to the active Python interpreter or on PATH."""
    scripts_dir = Path(sys.executable).resolve().parent
    for name in ("ct2-transformers-converter.exe", "ct2-transformers-converter"):
        candidate = scripts_dir / name
        if candidate.is_file():
            return str(candidate)

    found = shutil.which("ct2-transformers-converter")
    if found:
        return found

    raise FileNotFoundError(
        "ct2-transformers-converter not found. Install ctranslate2 / faster-whisper first."
    )


def convert_model(
    model_id: str,
    output_dir: Path,
    quantization: str = "int8",
    force: bool = False,
) -> Path:
    converter = find_converter_executable()
    output_dir = output_dir.resolve()

    if output_dir.exists() and (output_dir / "model.bin").is_file() and not force:
        print(f"CTranslate2 model already exists at {output_dir} (use --force to reconvert).")
        return output_dir

    output_dir.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        converter,
        "--model",
        model_id,
        "--output_dir",
        str(output_dir),
        "--quantization",
        quantization,
        "--copy_files",
        *COPY_FILES,
    ]
    if force:
        cmd.append("--force")

    print(f"Converting '{model_id}' -> {output_dir} (quantization={quantization}) ...")
    t0 = time.perf_counter()
    subprocess.run(cmd, check=True)
    ensure_tokenizer_json(model_id, output_dir)
    elapsed = time.perf_counter() - t0

    model_bin = output_dir / "model.bin"
    size_mb = model_bin.stat().st_size / (1024 * 1024) if model_bin.is_file() else 0.0
    print(f"\nConversion complete in {elapsed:.1f}s ({size_mb:.1f} MB model.bin)")
    print(f"Output directory: {output_dir}")
    print("\nTo enable faster-whisper with this model:")
    print("  PowerShell:")
    print('    $env:QURAN_SYNC_ASR_ENGINE = "faster-whisper"')
    print(f'    $env:QURAN_SYNC_ASR_MODEL = "{output_dir}"')
    print("    uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8765")
    print("\n  Or add to backend/.env:")
    print("    QURAN_SYNC_ASR_ENGINE=faster-whisper")
    print(f"    QURAN_SYNC_ASR_MODEL={output_dir}")
    return output_dir


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert a HuggingFace Whisper model to CTranslate2 format."
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"HuggingFace model ID or local path (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output directory for CTranslate2 model (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--quantization",
        default="int8",
        choices=("int8", "int8_float32", "int8_float16", "float16", "float32"),
        help="CTranslate2 quantization type (default: int8)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing output directory if present",
    )
    args = parser.parse_args()

    convert_model(
        model_id=args.model,
        output_dir=args.output,
        quantization=args.quantization,
        force=args.force,
    )


if __name__ == "__main__":
    main()
