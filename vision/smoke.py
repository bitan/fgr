"""Command-line smoke test - the tool the team runs in week 4.

    python -m vision.smoke samples/face.jpg
    python -m vision.smoke samples/face.jpg samples/face2.jpg   # similarity
    python -m vision.smoke --warmup                             # startup cost

Exit codes: 0 ok, 2 no face found, 3 models missing.

Every number it prints is a number the evaluation chapter can quote, which is
why it also prints the timings: a gate that takes 3 seconds per student is a
failed gate even at 99.9% accuracy.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from . import models
from .pipeline import AmbiguousFrame, FacePipeline, NoFaceDetected, similarity


def _describe(path: Path, pipeline: FacePipeline, strict: bool) -> dict:
    started = time.perf_counter()
    analysis = pipeline.analyse_path(path, strict_single=strict)
    elapsed = (time.perf_counter() - started) * 1000

    return {
        "image": str(path),
        "bytes": path.stat().st_size,
        "size": [analysis.image.width, analysis.image.height] if analysis.image else None,
        "detection": {
            "score": round(analysis.detection.score, 4),
            "bbox": [round(float(v), 1) for v in analysis.detection.bbox],
            "inter_ocular_px": round(analysis.detection.inter_ocular, 1),
            "others": len(analysis.also_detected),
        },
        "quality": {k: (round(v, 3) if isinstance(v, float) else v)
                    for k, v in analysis.quality.items()},
        "alignment": {"landmark_error_px": round(analysis.landmark_error, 3),
                      "shape": list(analysis.aligned.shape)},
        "embedding": {"dim": int(analysis.embedding.shape[0]),
                      "norm": round(float(np.linalg.norm(analysis.embedding)), 5),
                      "marker": pipeline.marker},
        "timing_ms": round(elapsed, 1),
        "_embedding": analysis.embedding,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FaceGate vision smoke test")
    parser.add_argument("images", nargs="*", help="image files (JPEG, PNG, WebP)")
    parser.add_argument("--warmup", action="store_true", help="report session startup cost")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--allow-multiple", action="store_true",
                        help="do not fail when several faces are present")
    args = parser.parse_args(argv)

    if not models.pipeline_ready():
        print("model files missing:", file=sys.stderr)
        for name, info in models.available().items():
            print(f"  {name}: {'present' if info['present'] else 'MISSING'}", file=sys.stderr)
        print("\nrun: python -m vision.models --fetch", file=sys.stderr)
        return 3

    pipeline = FacePipeline.from_models()

    if args.warmup:
        timings = pipeline.warmup()
        print(json.dumps({k: (round(v, 1) if isinstance(v, float) else v)
                          for k, v in timings.items()}, indent=2))
        if not args.images:
            return 0

    if not args.images:
        parser.print_help()
        return 0

    results, embeddings = [], {}
    for name in args.images:
        path = Path(name)
        if not path.exists():
            print(f"missing file: {path}", file=sys.stderr)
            return 2
        try:
            described = _describe(path, pipeline, strict=not args.allow_multiple)
        except NoFaceDetected as exc:
            print(f"{path}: no face found ({exc})", file=sys.stderr)
            return 2
        except AmbiguousFrame as exc:
            print(f"{path}: {exc}", file=sys.stderr)
            return 2
        embeddings[path.name] = described.pop("_embedding")
        results.append(described)

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for described in results:
            print(f"\n{described['image']}  ({described['bytes'] / 1024:.0f} KB, "
                  f"{described['size'][0]}x{described['size'][1]})")
            print(f"  detection   score={described['detection']['score']} "
                  f"bbox={described['detection']['bbox']} "
                  f"iod={described['detection']['inter_ocular_px']}px "
                  f"others={described['detection']['others']}")
            quality = described["quality"]
            print(f"  quality     blur={quality.get('blur_variance')} "
                  f"brightness={quality.get('brightness')} "
                  f"yaw={quality.get('yaw_deg')} pitch={quality.get('pitch_deg')} "
                  f"landmark_err={described['alignment']['landmark_error_px']}px")
            print(f"  embedding   dim={described['embedding']['dim']} "
                  f"norm={described['embedding']['norm']} model={described['embedding']['marker']}")
            print(f"  time        {described['timing_ms']} ms end to end")

    if len(embeddings) == 2:
        (name_a, emb_a), (name_b, emb_b) = list(embeddings.items())
        score = similarity(emb_a, emb_b)
        verdict = ("same person (above the 0.42 starting threshold)" if score >= 0.42
                   else "different people")
        print(f"\ncosine({name_a}, {name_b}) = {score:.4f}  -> {verdict}")
        print("Reminder: threshold and margin come from the validation set, not from this number.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
