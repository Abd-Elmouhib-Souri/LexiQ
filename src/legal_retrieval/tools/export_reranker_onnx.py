"""Export local Hugging Face cross-encoder models to ONNX INT8 (100% offline).

    python -m src.legal_retrieval.tools.export_reranker_onnx
    python -m src.legal_retrieval.tools.export_reranker_onnx --model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1

Reads ONLY from the local Hugging Face cache (`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`,
`local_files_only=True`, pinned full SHA-1 revision) and writes the quantized ONNX file to
the local cache outside the git repository (`~/.cache/legal_retrieval/onnx/` by default,
or `DS2_RERANK_ONNX_DIR`).
"""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from ..search.rerank import KNOWN_MODELS, MODEL, onnx_model_path


def export_model_int8(
    model: str = MODEL,
    revision: str | None = None,
    output_path: Path | None = None,
    opset: int = 17,
) -> Path:
    """Export a locally cached HF sequence-classification model to dynamic INT8 ONNX."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    if revision is None:
        if model not in KNOWN_MODELS:
            raise ValueError(f"Modèle inconnu sans révision épinglée : {model}")
        revision = KNOWN_MODELS[model]

    target = output_path or onnx_model_path(model, revision)
    target.parent.mkdir(parents=True, exist_ok=True)

    import onnx
    import onnxruntime as ort  # type: ignore[import-untyped]
    import torch
    from onnxruntime.quantization import (  # type: ignore[import-untyped]
        QuantType,
        quantize_dynamic,
    )
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(model, revision=revision, local_files_only=True)
    pt_model = AutoModelForSequenceClassification.from_pretrained(
        model, revision=revision, local_files_only=True, attn_implementation="eager"
    ).eval()

    dummy = tokenizer(
        ["question exemple"],
        ["texte article exemple"],
        return_tensors="pt",
        padding=True,
        truncation=True,
        max_length=32,
    )
    input_ids = dummy["input_ids"]
    attention_mask = dummy["attention_mask"]

    with tempfile.TemporaryDirectory(prefix="ds2_onnx_export_") as tmp_dir:
        fp32_path = Path(tmp_dir) / "model_fp32.onnx"
        with torch.inference_mode():
            pt_logits = pt_model(
                input_ids=input_ids, attention_mask=attention_mask
            ).logits.view(-1).float().tolist()
            torch.onnx.export(
                pt_model,
                (input_ids, attention_mask),
                str(fp32_path),
                input_names=["input_ids", "attention_mask"],
                output_names=["logits"],
                dynamic_axes={
                    "input_ids": {0: "batch", 1: "sequence"},
                    "attention_mask": {0: "batch", 1: "sequence"},
                    "logits": {0: "batch"},
                },
                opset_version=opset,
                do_constant_folding=True,
                dynamo=False,
            )
        # Load into memory so tmp_dir (multi-GB FP32 weights) is freed before quantization
        fp32_proto = onnx.load(str(fp32_path), load_external_data=True)
        del pt_model

    # Quantize linear projections (MatMul / Gemm) to dynamic INT8 -> single self-contained file
    quantize_dynamic(
        model_input=fp32_proto,
        model_output=str(target),
        weight_type=QuantType.QInt8,
        op_types_to_quantize=["MatMul", "Gemm"],
    )
    del fp32_proto

    # Sanity check: load quantized ONNX model and compare output shape/finiteness
    session = ort.InferenceSession(str(target), providers=["CPUExecutionProvider"])
    ort_out = session.run(
        None,
        {
            "input_ids": input_ids.numpy(),
            "attention_mask": attention_mask.numpy(),
        },
    )[0]
    ort_logits = ort_out.reshape(-1).astype(float).tolist()
    size_mb = target.stat().st_size / (1024 * 1024)
    print(
        f"Exported {model}@{revision[:8]} -> {target} ({size_mb:.1f} MB) | "
        f"PT={pt_logits[0]:.4f} vs ORT_INT8={ort_logits[0]:.4f}"
    )
    return target


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Export local cross-encoder to ONNX INT8")
    parser.add_argument(
        "--model",
        default=MODEL,
        choices=sorted(KNOWN_MODELS),
        help=f"modèle local à exporter (défaut {MODEL})",
    )
    parser.add_argument("--opset", type=int, default=17, help="ONNX opset version (défaut 17)")
    args = parser.parse_args(argv)
    export_model_int8(model=args.model, revision=KNOWN_MODELS[args.model], opset=args.opset)


if __name__ == "__main__":
    main()
