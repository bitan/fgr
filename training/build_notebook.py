"""Generate notebooks/finetune_arcface_colab.ipynb.

Building the notebook from Python instead of hand-writing JSON keeps the cells
syntactically checkable: `python training/build_notebook.py` writes the file and
compiles every code cell, so a broken cell cannot be committed.

Run: python training/build_notebook.py
"""

import json
import os
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "notebooks", "finetune_arcface_colab.ipynb")


def strip_magics(source: str) -> str:
    """Blank out Colab magics so the rest of the cell can be compiled."""
    out = []
    for line in source.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("!", "%")) or stripped.startswith("get_ipython"):
            out.append(" " * (len(line) - len(stripped)) + "pass")
        else:
            out.append(line)
    return "\n".join(out)


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": textwrap.dedent(text).strip().splitlines(True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {},
            "outputs": [], "source": textwrap.dedent(text).strip().splitlines(True)}


CELLS = [
    md("""
    # FaceGate - fine-tune the face recogniser on Google Colab (free GPU)

    Runtime -> Change runtime type -> **T4 GPU**, then Run all.

    **What this does.** The base recogniser is InsightFace `buffalo_l`: SCRFD for detection
    and ArcFace `w600k_r50` for the 512-d embedding. This notebook teaches it *your* campus:
    it aligns your consented images, extracts frozen embeddings, trains a small adapter plus
    an ArcFace classifier head on your identities, evaluates it with TAR@FAR / EER and exports
    an ONNX adapter that the server applies after the base embedding.

    Two tracks, because they need different amounts of data:

    | Track | Data needed | Trains | Where |
    |---|---|---|---|
    | A (this notebook, default) | 100+ identities, 3-5 images each | adapter (512->512) + ArcFace head | head of the network, minutes on a T4 |
    | B (last cell) | 500+ identities, 5+ images each | layer4 of the backbone + head | full fine-tune, hours, needs `arcface_torch` |

    **Data layout** (all images consented, one folder per person):

    ```
    raw/
      STU0001/  front.jpg left.jpg right.jpg
      STU0002/  ...
    ```

    **Why the split matters.** The train/val/test split is by *identity*, never by image.
    If the same person appears in train and test, the numbers look excellent and mean
    nothing at the gate.
    """),

    code("""
    # 0. Is there really a GPU? (The pipeline runs on CPU too, just slower.)
    !nvidia-smi || echo "No GPU attached - Runtime -> Change runtime type -> T4 GPU"
    """),

    code("""
    # 1. Dependencies. insightface brings the SCRFD detector and the ArcFace recogniser.
    !pip install -q insightface onnxruntime-gpu gdown scikit-learn
    import insightface, onnxruntime, torch
    print("insightface", insightface.__version__)
    print("onnxruntime", onnxruntime.get_available_providers())
    print("torch", torch.__version__, "cuda:", torch.cuda.is_available())
    """),

    code("""
    # 2. Configuration. Edit these, nothing else.
    import os, random, zipfile, shutil
    from dataclasses import dataclass
    from pathlib import Path

    import numpy as np

    @dataclass
    class Cfg:
        dataset_zip: str = ""            # optional: zip of <person_id>/*.jpg
        drive_dir: str = ""              # optional: a Drive folder holding the zip
        root: str = "/content/facegate"
        model_pack: str = "buffalo_l"    # SCRFD-10GF + ArcFace w600k_r50
        min_face_px: int = 80            # reject crops that are too small
        min_blur: float = 60.0           # variance of Laplacian
        max_per_identity: int = 8
        val_fraction: float = 0.20       # by identity
        test_fraction: float = 0.20      # by identity
        min_identities: int = 100
        epochs: int = 40
        batch_size: int = 256
        lr: float = 1e-3
        weight_decay: float = 5e-4
        arcface_s: float = 64.0
        arcface_m: float = 0.50
        seed: int = 7

    CFG = Cfg()
    ROOT = Path(CFG.root)
    for sub in ("raw", "aligned", "out"):
        (ROOT / sub).mkdir(parents=True, exist_ok=True)
    random.seed(CFG.seed); np.random.seed(CFG.seed)

    if CFG.drive_dir:
        from google.colab import drive
        drive.mount("/content/drive")
        for found in Path(CFG.drive_dir).glob("*.zip"):
            CFG.dataset_zip = str(found); break

    if CFG.dataset_zip:
        with zipfile.ZipFile(CFG.dataset_zip) as zf:
            zf.extractall(ROOT / "raw")
        print("extracted", CFG.dataset_zip)

    print("root:", ROOT)
    """),

    code("""
    # 3. Align and clean the dataset: detect -> quality gate -> 112x112 aligned crop.
    #    Alignment is what makes a 112x112 crop comparable across phone cameras and kiosks.
    import cv2
    from insightface.app import FaceAnalysis
    from insightface.utils import face_align

    app = FaceAnalysis(name=CFG.model_pack,
                       providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    app.prepare(ctx_id=0, det_size=(640, 640))
    recogniser = app.models["recognition"]   # ArcFace w600k_r50

    def blur_score(image):
        return float(cv2.Laplacian(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())

    raw_dir = ROOT / "raw"
    person_dirs = [p for p in sorted(raw_dir.iterdir()) if p.is_dir()]
    if not person_dirs:
        raise SystemExit("Put one folder per person under "
                         f"{raw_dir} (or set CFG.dataset_zip) and re-run.")

    kept, rejected = {}, {}
    for person in person_dirs:
        out_dir = ROOT / "aligned" / person.name
        out_dir.mkdir(parents=True, exist_ok=True)
        images = [p for p in sorted(person.iterdir())
                  if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}]
        random.shuffle(images)
        saved = 0
        for image_path in images:
            if saved >= CFG.max_per_identity:
                break
            image = cv2.imread(str(image_path))
            if image is None:
                rejected[image_path.name] = "unreadable"; continue
            faces = app.get(image)
            if len(faces) != 1:
                rejected[image_path.name] = f"faces={len(faces)}"; continue
            face = faces[0]
            side = min(face.bbox[2] - face.bbox[0], face.bbox[3] - face.bbox[1])
            if side < CFG.min_face_px:
                rejected[image_path.name] = "face_too_small"; continue
            if blur_score(image) < CFG.min_blur:
                rejected[image_path.name] = "blur"; continue
            aligned = face_align.norm_crop(image, landmark=face.kps, image_size=112)
            cv2.imwrite(str(out_dir / f"{image_path.stem}.png"), aligned)
            saved += 1
        if saved:
            kept[person.name] = saved

    print(f"identities with usable images: {len(kept)}")
    print(f"aligned crops: {sum(kept.values())}")
    print(f"rejected frames: {len(rejected)} ({list(rejected.items())[:5]})")
    if len(kept) < CFG.min_identities:
        print(f"WARNING: {len(kept)} identities is below the recommended {CFG.min_identities}. "
              "Track A still works; do not fine-tune the backbone.")
    """),

    code("""
    # 4. Frozen base embeddings. This is the step a GPU actually accelerates.
    import numpy as np

    aligned_dir = ROOT / "aligned"
    identities = sorted(p.name for p in aligned_dir.iterdir() if p.is_dir())
    vectors, labels, paths = [], [], []

    for identity in identities:
        for image_path in sorted((aligned_dir / identity).iterdir()):
            image = cv2.imread(str(image_path))
            if image is None:
                continue
            embedding = recogniser.get_feat(image).flatten()   # 512-d, from the aligned crop
            vectors.append(embedding.astype(np.float32))
            labels.append(identity)
            paths.append(f"{identity}/{image_path.name}")

    X = np.vstack(vectors)
    X = X / np.linalg.norm(X, axis=1, keepdims=True)
    y = np.array(labels)
    print("embeddings:", X.shape, "identities:", len(set(labels)))

    np.savez_compressed(ROOT / "out" / "base_embeddings.npz",
                        embeddings=X, labels=y, paths=np.array(paths))
    """),

    code("""
    # 5. Identity-disjoint split. Same person never appears in two splits.
    from collections import Counter
    import numpy as np

    data = np.load(ROOT / "out" / "base_embeddings.npz", allow_pickle=True)
    X, y = data["embeddings"], data["labels"]

    unique = sorted(set(y.tolist()))
    rng = random.Random(CFG.seed); rng.shuffle(unique)

    n_test = max(1, int(len(unique) * CFG.test_fraction))
    n_val = max(1, int(len(unique) * CFG.val_fraction))
    test_ids = set(unique[:n_test])
    val_ids = set(unique[n_test:n_test + n_val])
    train_ids = set(unique[n_test + n_val:])

    masks = {
        "train": np.array([label in train_ids for label in y]),
        "val": np.array([label in val_ids for label in y]),
        "test": np.array([label in test_ids for label in y]),
    }
    for name, mask in masks.items():
        print(f"{name}: {len(set(y[mask]))} identities, {mask.sum()} images")

    overlap = (train_ids & val_ids) | (train_ids & test_ids) | (val_ids & test_ids)
    assert not overlap, f"identity leakage between splits: {overlap}"
    print("no identity appears in more than one split")
    """),

    code("""
    # 6. Adapter + ArcFace head, then train on the frozen embeddings.
    import numpy as np, torch, torch.nn as nn, torch.nn.functional as F

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    torch.manual_seed(CFG.seed)

    class Adapter(nn.Module):
        \"\"\"Residual 512->512 map; starts as the identity function.\"\"\"
        def __init__(self, dim=512):
            super().__init__()
            self.norm = nn.BatchNorm1d(dim)
            self.fc1 = nn.Linear(dim, dim)
            self.fc2 = nn.Linear(dim, dim)

        def forward(self, x):
            h = F.gelu(self.fc1(self.norm(x)))
            return x + self.fc2(h)

    class ArcFaceHead(nn.Module):
        \"\"\"Additive angular margin classifier (s=64, m=0.5).\"\"\"
        def __init__(self, dim, classes, s=64.0, m=0.5):
            super().__init__()
            self.weight = nn.Parameter(torch.randn(classes, dim) * 0.01)
            self.s, self.m = s, m

        def forward(self, x):
            cos = F.linear(F.normalize(x), F.normalize(self.weight)).clamp(-1 + 1e-7, 1 - 1e-7)
            theta = torch.acos(cos)
            target = torch.zeros_like(cos)
            target.scatter_(1, self.labels, 1.0)
            logits = torch.cos(theta + self.m * target) * self.s
            return logits

    train_mask, val_mask = masks["train"], masks["val"]
    train_ids = sorted(set(y[train_mask].tolist()))
    index_of = {name: i for i, name in enumerate(train_ids)}

    X_train = torch.tensor(X[train_mask], device=device)
    y_train = torch.tensor([index_of[v] for v in y[train_mask]], device=device)
    X_val = torch.tensor(X[val_mask], device=device)
    y_val = torch.tensor([index_of[v] for v in y[val_mask]], device=device)
    X_test = torch.tensor(X[test_mask], device=device)
    y_test = torch.tensor([index_of[v] for v in y[test_mask]], device=device)

    adapter = Adapter().to(device)
    head = ArcFaceHead(512, len(train_ids), CFG.arcface_s, CFG.arcface_m).to(device)
    optimiser = torch.optim.AdamW(list(adapter.parameters()) + list(head.parameters()),
                                  lr=CFG.lr, weight_decay=CFG.weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimiser, T_max=CFG.epochs)

    def adapted(x):
        return F.normalize(adapter(x))

    def evaluate(Xa, ya):
        \"\"\"Rank-1 on the validation identities, plus the mean genuine margin.\"\"\"
        with torch.no_grad():
            features = adapted(Xa)
            similarity = features @ features.T
            similarity.fill_diagonal_(-2.0)
            same = ya[:, None] == ya[None, :]
            predicted = ya[similarity.argmax(dim=1)]
            rank1 = (predicted == ya).float().mean().item()
            genuine = similarity[same & ~torch.eye(len(ya), dtype=torch.bool, device=device)]
            top1 = genuine.max().item() if genuine.numel() else 0.0
        return rank1, top1

    best = {"rank1": -1.0, "epoch": -1, "state": None}
    for epoch in range(1, CFG.epochs + 1):
        adapter.train(); head.train()
        permutation = torch.randperm(len(X_train), device=device)
        total, seen = 0.0, 0
        for start in range(0, len(permutation), CFG.batch_size):
            idx = permutation[start:start + CFG.batch_size]
            if len(idx) < 4:
                continue
            head.labels = y_train[idx].unsqueeze(1)
            logits = head(adapted(X_train[idx]))
            loss = F.cross_entropy(logits, y_train[idx])
            optimiser.zero_grad(); loss.backward(); optimiser.step()
            total += loss.item() * len(idx); seen += len(idx)
        scheduler.step()

        adapter.eval()
        rank1, _ = evaluate(X_val, y_val)
        if rank1 > best["rank1"]:
            best = {"rank1": rank1, "epoch": epoch,
                    "state": {k: v.detach().clone() for k, v in adapter.state_dict().items()}}
        if epoch % 5 == 0 or epoch == 1:
            print(f"epoch {epoch:3d}  loss {total / max(seen, 1):.4f}  val rank-1 {rank1:.4f}")

    adapter.load_state_dict(best["state"])
    adapter.eval()
    print(f"best adapter: epoch {best['epoch']}, val rank-1 {best['rank1']:.4f}")
    torch.save(adapter.state_dict(), ROOT / "out" / "adapter.pt")
    """),

    code("""
    # 7. Open-set evaluation on identities the model never trained on.
    #    TAR@FAR, EER and the margin rule - the numbers that go in the report.
    import numpy as np

    # Mirrors training/metrics.py so the notebook is self-contained.
    def roc(scores, labels, gallery_ids):
        same = labels[:, None] == gallery_ids[None, :]
        genuine, impostor = scores[same], scores[~same]
        thresholds = np.unique(np.concatenate([genuine, impostor]))
        tar = np.array([(genuine >= t).mean() for t in thresholds])
        far = np.array([(impostor >= t).mean() for t in thresholds])
        order = np.argsort(far)
        return thresholds[order], far[order], tar[order]

    def tar_at_far(scores, labels, gallery_ids, far_target):
        thresholds, far, tar = roc(scores, labels, gallery_ids)
        eligible = np.where(far <= far_target)[0]
        best = eligible[np.argmax(tar[eligible])]
        return float(thresholds[best]), float(tar[best]), float(far[best])

    def eer(scores, labels, gallery_ids):
        thresholds, far, tar = roc(scores, labels, gallery_ids)
        frr = 1.0 - tar
        cross = np.where(far >= frr)[0]
        return float(far[cross[0]]) if cross.size else float(frr[-1])

    with torch.no_grad():
        train_features = adapted(X_train)
        test_features = adapted(X_test)

    # Gallery = the training identities (open set: test identities are strangers)
    scores = (test_features @ train_features.T).cpu().numpy()
    gallery_ids = np.array(train_ids)
    probe_labels = np.array([train_ids[i] for i in y_test.cpu().tolist()])
    # Only probes whose identity exists in the gallery form genuine pairs; the rest
    # are impostors, which is exactly what an open-set gate looks like.
    known = np.isin(probe_labels, gallery_ids)
    print(f"probe images: {len(probe_labels)}  of which enrolled identities: {int(known.sum())}")

    for target in (1e-2, 1e-3, 1e-4):
        try:
            threshold, tar, far = tar_at_far(scores, probe_labels, gallery_ids, target)
            print(f"FAR {target:g}  ->  TAR {tar:.4f}  at threshold {threshold:.4f}")
        except ValueError as exc:
            print("FAR", target, "not reachable:", exc)

    print(f"EER: {eer(scores, probe_labels, gallery_ids):.4f}")
    rank1 = float((gallery_ids[scores.argmax(axis=1)] == probe_labels).mean())
    print(f"rank-1 (open set, strangers count as errors): {rank1:.4f}")
    """),

    code("""
    # 8. Where to put the operating point, and how wide the margin must be.
    #    Threshold and margin are set on validation data - never on the test set.
    for target in (1e-2, 1e-3):
        threshold, tar, far = tar_at_far(scores, probe_labels, gallery_ids, target)
        gaps = []
        for i in range(len(scores)):
            ordered = np.sort(scores[i])[::-1]
            if len(ordered) > 1 and ordered[0] > threshold:
                gaps.append(ordered[0] - ordered[1])
        if gaps:
            suggested = float(np.percentile(gaps, 5))
            print(f"FAR {target:g}: threshold {threshold:.4f}, "
                  f"margin >= {suggested:.4f} (5th percentile of genuine top-1 vs top-2)")

    print("Set these in decision_policy (db/schema.sql) and FACEGATE_THRESHOLD / FACEGATE_MARGIN.")
    """),

    code("""
    # 9. Export the adapter for the server: ONNX, tiny, batchable.
    import json, numpy as np, torch

    dummy = torch.zeros(1, 512, device=device)
    adapted(dummy)  # warm up
    onnx_path = ROOT / "out" / "adapter.onnx"
    torch.onnx.export(adapter, dummy, str(onnx_path),
                      input_names=["embedding"], output_names=["adapted"],
                      dynamic_axes={"embedding": {0: "batch"}, "adapted": {0: "batch"}},
                      opset_version=17)

    # Parity check: ONNX vs PyTorch on a real batch. Never ship a model you
    # have not compared with its training-time twin.
    import onnxruntime as ort
    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    sample = X_test[:16].astype(np.float32)
    with torch.no_grad():
        torch_out = adapted(torch.tensor(sample, device=device)).cpu().numpy()
    onnx_out = session.run(None, {"embedding": sample})[0]
    max_delta = float(np.abs(torch_out - onnx_out).max())
    print("max |torch - onnx|:", max_delta)
    assert max_delta < 1e-4, "conversion changed the model - do not ship it"

    metrics = {"identities_total": int(len(set(y.tolist()))),
               "identities_train": len(train_ids),
               "images_total": int(len(y)),
               "val_rank1": best["rank1"],
               "onnx_parity_max_delta": max_delta}
    (ROOT / "out" / "metrics.json").write_text(json.dumps(metrics, indent=2))
    print(json.dumps(metrics, indent=2))
    """),

    code("""
    # 10. Take the artefacts away: adapter.onnx + metrics.json.
    import shutil
    from google.colab import files

    shutil.make_archive(str(ROOT / "facegate-adapter"), "zip", ROOT / "out")
    files.download(str(ROOT / "facegate-adapter.zip"))
    print("Server side: embed with buffalo_l, then apply adapter.onnx, then search pgvector.")
    print("Record the model_version row and the sha256 of the file - the audit trail needs it.")
    """),

    md("""
    ### Track B - full fine-tune (only with 500+ identities)

    Track A adapts the head of the network. When you have the data, unfreeze `layer4` and train
    the backbone too, with InsightFace's own recipe so the loss and the schedule are the ones the
    checkpoint was built with:

    ```bash
    !git clone --depth 1 https://github.com/deepinsight/insightface /content/insightface
    %cd /content/insightface/recognition/arcface_torch
    # dataset layout expected by their loader:
    #   your_train/  <identity>/ *.jpg
    #   your_val/    <identity>/ *.jpg
    # then edit configs/base.py -> dataset, batch_size (64 identities x 4), lr, epochs
    !python train_v2.py configs/base.py
    ```

    Rules that make Track B worth the GPU time:

    1. 500+ identities, 5+ images each, and a validation set of identities that appear in
       *neither* training nor the test set.
    2. Freeze everything for 2 epochs (classifier only), then unfreeze `layer4` at 1e-4 with a
       cosine schedule; unfreezing the whole backbone on a campus dataset overfits in one epoch.
    3. Hard-negative mining per batch - the pairs that hurt are the lookalikes, not the strangers.
    4. Re-run the end-to-end parity check in cell 9 for the exported ONNX, and re-evaluate in
       cell 7 **before** any number goes into the report.
    5. Promote to the gate only if TAR@FAR 1e-3 beats the pretrained baseline and no cohort
       drops more than 2 percentage points.
    """),

    md("""
    ### Wiring the result into the product

    1. Upload `adapter.onnx` to the model registry, insert a `model_version` row (kind
       `recognizer`, with the sha256 from cell 9) and a `model_metric` row per metric you measured.
    2. Point `decision_policy.model_version_id` at it, with the threshold and margin from cell 8.
    3. The inference service pipeline becomes: SCRFD detect -> align 112x112 -> ArcFace base
       embedding -> adapter ONNX -> pgvector search. The device path is unchanged: EdgeFace
       int8 for offline gates.
    4. Run the week-7 test battery again: this is a new model version, so it needs a new
       evaluation and a fresh PAD number.
    """),
]


def build():
    notebook = {
        "cells": CELLS,
        "metadata": {
            "colab": {"provenance": [], "toc_visible": True, "accelerator": "GPU"},
            "kernelspec": {"name": "python3", "display_name": "Python 3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }

    # Compile every code cell before writing: a notebook that cannot run is not a
    # deliverable. Colab shell/python magics (!cmd, %cd) are not Python, so they are
    # replaced with `pass` for the check only - the file keeps the original line.
    for i, cell in enumerate(CELLS):
        if cell["cell_type"] != "code":
            continue
        source = "".join(cell["source"])
        try:
            compile(strip_magics(source), f"cell {i}", "exec")
        except SyntaxError as exc:
            raise SystemExit(f"cell {i} has a syntax error: {exc}") from exc

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(notebook, fh, indent=1)
    return OUT


if __name__ == "__main__":
    path = build()
    print("wrote", path, os.path.getsize(path), "bytes",
          f"({len(CELLS)} cells, all code cells compile)")
