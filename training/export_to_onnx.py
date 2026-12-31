#!/usr/bin/env python3
"""Export a trained Stage-2 `other`-splitter PyTorch checkpoint to ONNX.

Produces a stereo ``(batch, 2, samples) -> (batch, n_stems, 2, samples)`` graph
at opset 17, optionally applies dynamic INT8 quantization for faster CPU-only
inference, verifies numerical parity against ONNX Runtime CPU, and writes a
sibling ``<model>.meta.json`` file.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

DEFAULT_STEMS: tuple[str, ...] = (
    "synth_lead",
    "synth_pad",
    "bell_pluck",
    "strings",
    "brass",
    "other_residual",
)


def _require_package(name: str, pip_hint: str) -> Any:
    try:
        return __import__(name)
    except ImportError as exc:
        raise RuntimeError(
            f"Missing required package '{name}'. Install it with: pip install {pip_hint}"
        ) from exc


def _load_config(config_path: Path) -> dict[str, Any]:
    yaml = _require_package("yaml", "pyyaml")
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in config file: {config_path}")
    return data


def _extract_model_meta(config: dict[str, Any]) -> tuple[list[str], int]:
    model_cfg = config.get("model") or {}
    audio_cfg = config.get("audio") or {}
    train_cfg = config.get("training") or {}

    stems = model_cfg.get("sources") or train_cfg.get("instruments") or list(DEFAULT_STEMS)
    sample_rate = int(audio_cfg.get("sample_rate", 44100))
    return [str(s) for s in stems], sample_rate


def _build_scnet_model(config: dict[str, Any]) -> Any:
    """Instantiate SCNet from MSST's ``models.scnet`` package."""
    try:
        from models.scnet import SCNet  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Could not import 'models.scnet'. Run this script from inside the "
            "Music-Source-Separation-Training (MSST) repo or add it to PYTHONPATH."
        ) from exc

    model_cfg = dict(config.get("model") or {})
    return SCNet(**model_cfg)


def _load_checkpoint(model: Any, checkpoint_path: Path, torch_mod: Any) -> Any:
    state = torch_mod.load(str(checkpoint_path), map_location="cpu")
    if isinstance(state, dict):
        for key in ("state_dict", "model", "model_state_dict"):
            if key in state and isinstance(state[key], dict):
                state = state[key]
                break
    cleaned = {
        (k.removeprefix("module.") if isinstance(k, str) else k): v
        for k, v in state.items()
    }
    model.load_state_dict(cleaned, strict=False)
    model.eval()
    return model


def _verify_parity(
    torch_model: Any,
    onnx_path: Path,
    chunk_samples: int,
    torch_mod: Any,
    ort_mod: Any,
    np_mod: Any,
) -> dict[str, float]:
    torch_mod.manual_seed(0)
    sample = torch_mod.randn(1, 2, chunk_samples, dtype=torch_mod.float32)

    with torch_mod.no_grad():
        ref = torch_model(sample).cpu().numpy()

    session = ort_mod.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    got = session.run(None, {input_name: sample.numpy()})[0]

    diff = np_mod.abs(ref - got)
    return {
        "max_abs_diff": float(diff.max()),
        "mean_abs_diff": float(diff.mean()),
    }


def export_model(
    checkpoint: Path,
    config_path: Path,
    out_path: Path,
    model_type: str = "scnet",
    opset: int = 17,
    quantize_int8: bool = False,
    chunk_samples: int = 485100,
    verify: bool = False,
) -> dict[str, Any]:
    """Export a trained checkpoint to ONNX and write sibling ``.meta.json``."""
    torch = _require_package("torch", "torch")
    _require_package("onnx", "onnx")
    ort = _require_package("onnxruntime", "onnxruntime")
    np = _require_package("numpy", "numpy")

    if not checkpoint.is_file():
        raise FileNotFoundError(f"Checkpoint not found: {checkpoint}")
    if not config_path.is_file():
        raise FileNotFoundError(f"Config not found: {config_path}")

    config = _load_config(config_path)
    stems, sample_rate = _extract_model_meta(config)

    if model_type.lower() != "scnet":
        raise ValueError(f"Unsupported model_type: {model_type!r} (only 'scnet' is currently supported)")

    model = _build_scnet_model(config)
    model = _load_checkpoint(model, checkpoint, torch)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fp32_path = out_path.with_suffix(".fp32.onnx") if quantize_int8 else out_path

    dummy = torch.randn(1, 2, chunk_samples, dtype=torch.float32)
    torch.onnx.export(
        model,
        dummy,
        str(fp32_path),
        export_params=True,
        opset_version=opset,
        do_constant_folding=True,
        input_names=["mixture"],
        output_names=["stems"],
        dynamic_axes={
            "mixture": {0: "batch", 2: "samples"},
            "stems": {0: "batch", 3: "samples"},
        },
    )

    final_path = fp32_path
    if quantize_int8:
        from onnxruntime.quantization import QuantType, quantize_dynamic  # type: ignore[import-untyped]

        quantize_dynamic(
            model_input=str(fp32_path),
            model_output=str(out_path),
            weight_type=QuantType.QUInt8,
        )
        final_path = out_path

    parity: dict[str, float] | None = None
    if verify:
        parity = _verify_parity(model, final_path, chunk_samples, torch, ort, np)

    meta: dict[str, Any] = {
        "model_type": model_type,
        "onnx_file": final_path.name,
        "stems": stems,
        "num_stems": len(stems),
        "sample_rate": sample_rate,
        "chunk_samples": chunk_samples,
        "opset": opset,
        "quantized": bool(quantize_int8),
        "parity": parity,
    }
    meta_path = final_path.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export a trained Stage-2 `other`-splitter PyTorch checkpoint to ONNX."
    )
    parser.add_argument("--checkpoint", required=True, type=Path, help="Path to trained PyTorch checkpoint.")
    parser.add_argument("--config", required=True, type=Path, help="Path to MSST YAML config.")
    parser.add_argument("--out", required=True, type=Path, help="Destination .onnx path.")
    parser.add_argument("--model-type", default="scnet", help="Model architecture type (default: scnet).")
    parser.add_argument("--opset", type=int, default=17, help="ONNX opset version (default: 17).")
    parser.add_argument(
        "--quantize-int8",
        action="store_true",
        help="Apply dynamic QUInt8 quantization for lower RAM and faster CPU inference.",
    )
    parser.add_argument(
        "--chunk-samples",
        type=int,
        default=485100,
        help="Dummy stereo length used for tracing and parity checks (default: 485100).",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify numerical parity between PyTorch and ONNX Runtime CPU.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        meta = export_model(
            checkpoint=args.checkpoint,
            config_path=args.config,
            out_path=args.out,
            model_type=args.model_type,
            opset=args.opset,
            quantize_int8=args.quantize_int8,
            chunk_samples=args.chunk_samples,
            verify=args.verify,
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
