"""Model registry.

The recognition pipeline needs two files from the InsightFace `buffalo_l` pack:

    det_10g.onnx    SCRFD-10GF detector (also returns the 5 landmarks)
    w600k_r50.onnx  ArcFace ResNet50 recogniser, trained on WebFace600K, 512-d

They are not committed: 288 MB of weights do not belong in git, and the licence
is research / non-commercial, so the repository ships a fetcher instead and the
deployment decides where the weights live.

    python -m vision.models --fetch        # download, extract, verify, verify hash
    python -m vision.models                # report what is present

Set FACEGATE_MODELS_DIR to keep the weights outside the repository (recommended
for the gate server, where they live on the encrypted volume).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

PACK_URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
PACK_NAME = "buffalo_l"
MANIFEST = "manifest.json"


class ModelMissing(RuntimeError):
    """Raised when a required model file is not on disk."""


@dataclass(frozen=True)
class ModelFile:
    name: str
    role: str
    description: str


MODEL_FILES = (
    ModelFile("det_10g.onnx", "detector",
              "SCRFD-10GF: face boxes + 5 landmarks at three feature strides"),
    ModelFile("w600k_r50.onnx", "embedder",
              "ArcFace ResNet50 (WebFace600K): 512-d embedding from a 112x112 crop"),
)

# Extra files the pack carries; extracted only when asked for, because nothing
# in the gate path uses them yet.
OPTIONAL_FILES = ("2d106det.onnx", "1k3d68.onnx", "genderage.onnx")


def models_dir() -> Path:
    configured = os.getenv("FACEGATE_MODELS_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parent.parent / "models"


def _sha256(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def _manifest_path(directory: Path) -> Path:
    return directory / MANIFEST


def read_manifest(directory: Path | None = None) -> dict:
    directory = directory or models_dir()
    path = _manifest_path(directory)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}


def write_manifest(entries: dict, directory: Path | None = None) -> Path:
    directory = directory or models_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = _manifest_path(directory)
    path.write_text(json.dumps(entries, indent=2, sort_keys=True))
    return path


def _download(url: str, target: Path, timeout: int = 60) -> None:
    """Download with resume, so a dropped connection does not start over."""
    target.parent.mkdir(parents=True, exist_ok=True)
    existing = target.stat().st_size if target.exists() else 0
    request = urllib.request.Request(url, headers={"User-Agent": "facegate-model-fetch/0.1"})
    if existing:
        request.add_header("Range", f"bytes={existing}-")
    mode = "ab" if existing else "wb"
    with urllib.request.urlopen(request, timeout=timeout) as response, target.open(mode) as fh:
        shutil.copyfileobj(response, fh, length=1 << 20)


def fetch(pack_zip: Path | None = None, keep_zip: bool = False,
          include_optional: bool = False, log=print) -> dict:
    """Fetch, extract and hash the model files. Returns the manifest entries."""
    directory = models_dir()
    directory.mkdir(parents=True, exist_ok=True)
    archive = pack_zip or (directory / f"{PACK_NAME}.zip")

    if not archive.exists():
        log(f"downloading {PACK_URL}")
        _download(PACK_URL, archive)
    log(f"archive: {archive} ({archive.stat().st_size / 1e6:.1f} MB)")

    wanted = {m.name for m in MODEL_FILES}
    if include_optional:
        wanted |= set(OPTIONAL_FILES)

    with zipfile.ZipFile(archive) as zf:
        names = {Path(n).name: n for n in zf.namelist()}
        missing = wanted - set(names)
        if missing:
            raise ModelMissing(f"{archive.name} does not contain {sorted(missing)}")
        for name in sorted(wanted):
            log(f"extracting {name}")
            with zf.open(names[name]) as src, (directory / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)

    entries = {}
    for name in sorted(wanted):
        path = directory / name
        entries[name] = {"bytes": path.stat().st_size, "sha256": _sha256(path)}
        log(f"  {name}: {path.stat().st_size / 1e6:.1f} MB sha256={entries[name]['sha256'][:16]}...")
    write_manifest(entries, directory)

    if not keep_zip:
        archive.unlink()
        log("archive removed (pass keep_zip=True to keep it)")
    return entries


def path_for(name: str) -> Path | None:
    candidate = models_dir() / name
    return candidate if candidate.exists() else None


def require(name: str) -> Path:
    found = path_for(name)
    if found is None:
        raise ModelMissing(
            f"{name} not found in {models_dir()}. Run `python -m vision.models --fetch` "
            f"or set FACEGATE_MODELS_DIR to a directory that contains it."
        )
    return found


def available(verify_hash: bool = False) -> dict:
    """Report each expected file: present, size, and whether the hash matches."""
    manifest = read_manifest()
    report = {}
    for model in MODEL_FILES:
        found = path_for(model.name)
        entry = {"role": model.role, "present": found is not None}
        if found is not None:
            entry["bytes"] = found.stat().st_size
            expected = manifest.get(model.name, {}).get("sha256")
            if expected:
                entry["sha256_matches"] = (not verify_hash) or (_sha256(found) == expected)
        report[model.name] = entry
    return report


def pipeline_ready() -> bool:
    return all(path_for(m.name) is not None for m in MODEL_FILES)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    directory = models_dir()

    if "--fetch" in argv:
        entries = fetch(include_optional="--all" in argv, keep_zip="--keep-zip" in argv)
        print(f"\n{len(entries)} model file(s) ready in {directory}")
        return 0

    print(f"models directory: {directory}")
    report = available(verify_hash="--verify" in argv)
    for name, info in report.items():
        state = "present" if info["present"] else "MISSING"
        size = f"{info.get('bytes', 0) / 1e6:.1f} MB" if info["present"] else "-"
        hash_note = ""
        if "sha256_matches" in info:
            hash_note = " hash ok" if info["sha256_matches"] else " HASH MISMATCH"
        print(f"  {name:16s} {info['role']:9s} {state:8s} {size}{hash_note}")
    if not pipeline_ready():
        print("\nrun: python -m vision.models --fetch")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
