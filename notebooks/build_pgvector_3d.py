"""Generate notebooks/pgvector_3d.ipynb.

A teaching notebook: it reads the ArcFace 512-d vectors that pgvector stores and
projects them into 3D so the gallery can be looked at. The projection is for the
eye only - the decision still runs over all 512 dimensions.

Building the notebook from Python keeps every code cell compile-checked, the same
way training/build_notebook.py does.

Run: python notebooks/build_pgvector_3d.py
"""

import json
import os
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "pgvector_3d.ipynb")


def strip_magics(source: str) -> str:
    """Blank out IPython magics so the rest of the cell can be compiled."""
    out = []
    for line in source.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("!", "%")) or stripped.startswith("get_ipython"):
            out.append(" " * (len(line) - len(stripped)) + "pass")
        else:
            out.append(line)
    return "\n".join(out)


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {},
            "source": textwrap.dedent(text).strip().splitlines(True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {},
            "outputs": [], "source": textwrap.dedent(text).strip().splitlines(True)}


CELLS = [
    md("""
    # FaceGate — see the pgvector gallery in 3D

    pgvector is a real vector database. Every enrolled person has one
    `face_template.embedding` of type `vector(512)`: 512 numbers produced by
    ArcFace. Matching is the cosine angle between the probe and each template, and
    the HNSW index searches that 512-dimensional space.

    This notebook makes that space **visible**: it loads the vectors, projects them
    down to three dimensions with PCA (or UMAP if you have it), and draws them.

    > **The 3D plot is an illustration, not the measurement.** No 512-d vector can
    > be drawn honestly in 3-4 dimensions. PCA/UMAP preserve *neighbourhoods* well
    > enough to see clusters, but the allow/deny decision in
    > `backend/app/domain/policy.py` always uses all 512 dimensions.

    **Where the points come from**, in order:

    1. a live PostgreSQL + pgvector database (`DATABASE_URL`), using the active
       `face_template` rows (or accepted `enrolment_sample` rows when no template
       exists yet);
    2. otherwise, the real recogniser in this repository run over
       `samples/face.jpg` and its variants;
    3. otherwise, clearly-labelled synthetic vectors so the projection still
       teaches the idea when the 288 MB weights are absent.

    Run it from the repository root (or from `notebooks/`; it finds the root).
    """),
    code("""
    # Optional: an interactive Plotly view. Without it the notebook falls back to
    # Matplotlib's 3D axes, which still rotates in a live Jupyter session.
    # %pip install -q plotly
    """),
    md("""
    ## 0. Setup

    The kernel needs the same packages as the backend (`numpy`, `opencv-python`,
    `onnxruntime`, `SQLAlchemy`, `psycopg`) plus `scikit-learn`. Those are already
    in `backend/requirements.txt`. Plotly and UMAP are optional.
    """),
    code("""
    import importlib.util
    import os
    import sys
    from pathlib import Path

    import numpy as np

    def find_repo_root(start: Path | None = None) -> Path:
        here = (start or Path.cwd()).resolve()
        for candidate in (here, *here.parents):
            if (candidate / "vision" / "pipeline.py").exists() and \\
               (candidate / "db" / "schema.sql").exists():
                return candidate
        return here

    ROOT = find_repo_root()
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    DATABASE_URL = os.getenv(
        "DATABASE_URL", "postgresql+psycopg://facegate:facegate@localhost:5432/facegate")
    PROJECTION = os.getenv("FACEGATE_3D_PROJECTION", "auto")   # auto | pca | umap
    MAX_POINTS = int(os.getenv("FACEGATE_3D_MAX_POINTS", "400"))

    def has_module(name: str) -> bool:
        return importlib.util.find_spec(name) is not None

    HAS_PLOTLY = has_module("plotly")
    HAS_UMAP = has_module("umap")

    print("repo root :", ROOT)
    print("database  :", DATABASE_URL.split("@")[-1])
    print("plotly    :", HAS_PLOTLY, "| umap:", HAS_UMAP,
          "| projection:", PROJECTION)
    """),
    md("""
    ## 1. The vectors, straight from PostgreSQL

    `face_template.embedding` is `vector(512)`. A plain `psql` session shows it as
    text (`[0.01,-0.02,...]`), which is what this cell parses. The query also joins
    `person` so each point can carry a name; a gate never shows that name for a
    denied face, but the gallery view is an admin tool.

    If no templates exist yet, the same shape is read from
    `enrolment_sample.embedding` (the per-photo vectors kept for rebuilding a
    batch template).
    """),
    code("""
    def parse_vector(text_value) -> np.ndarray:
        \"\"\"pgvector comes back as text: '[0.013,-0.221,...]'.\"\"\"
        raw = str(text_value).strip()
        if raw.startswith("[") and raw.endswith("]"):
            raw = raw[1:-1]
        return np.asarray([float(part) for part in raw.split(",")], dtype=np.float32)

    def _query(engine, sql: str, limit: int):
        from sqlalchemy import text
        with engine.connect() as conn:
            return conn.execute(text(sql), {"limit": limit}).mappings().all()

    def load_from_postgres(url: str, limit: int = MAX_POINTS) -> list[dict]:
        try:
            from sqlalchemy import create_engine
        except Exception as exc:                     # pragma: no cover - optional path
            print("SQLAlchemy is not installed:", exc)
            return []

        try:
            engine = create_engine(url, connect_args={"connect_timeout": 3})
            templates = _query(engine, \"\"\"
                SELECT p.id::text            AS person_id,
                       p.full_name           AS full_name,
                       mv.name || ' ' || mv.version AS model_version,
                       ft.embedding::text    AS embedding
                FROM face_template ft
                JOIN person p ON p.id = ft.person_id
                JOIN model_version mv ON mv.id = ft.model_version_id
                WHERE ft.status = 'active'
                ORDER BY p.full_name
                LIMIT :limit\"\"\", limit)
        except Exception as exc:
            print("No live pgvector database:", type(exc).__name__,
                  "-", str(exc).splitlines()[0][:120])
            return []

        records = []
        for row in templates:
            records.append({
                "identity": row["full_name"],
                "person_id": row["person_id"],
                "capture": row["model_version"],
                "group": row["full_name"],
                "vector": parse_vector(row["embedding"]),
                "origin": "face_template",
            })
        if records:
            print(f"{len(records)} active face_template rows from PostgreSQL")
            return records

        try:
            samples = _query(engine, \"\"\"
                SELECT p.id::text         AS person_id,
                       p.full_name        AS full_name,
                       es.sample_index    AS sample_index,
                       es.embedding::text AS embedding
                FROM enrolment_sample es
                JOIN enrolment_session s ON s.id = es.session_id
                JOIN person p ON p.id = s.person_id
                WHERE es.accepted AND es.embedding IS NOT NULL
                ORDER BY p.full_name, es.sample_index
                LIMIT :limit\"\"\", limit)
        except Exception as exc:
            print("face_template is empty and enrolment_sample could not be read:",
                  type(exc).__name__)
            return []

        for row in samples:
            records.append({
                "identity": row["full_name"],
                "person_id": row["person_id"],
                "capture": f"photo {row['sample_index']}",
                "group": row["full_name"],
                "vector": parse_vector(row["embedding"]),
                "origin": "enrolment_sample",
            })
        print(f"{len(records)} accepted enrolment_sample rows from PostgreSQL "
              "(no templates yet)")
        return records

    records = load_from_postgres(DATABASE_URL)
    """),
    md("""
    ## 2. Fallback: build vectors with the recogniser in this repo

    When the database is not running (the default `FACEGATE_STORE=memory` demo), the
    notebook embeds the sample frames itself, using exactly the pipeline the gate
    uses: decode → SCRFD detect → align → ArcFace.

    It creates deliberate variations of one face (rotations, exposure, JPEG
    recompression, a flip) so the plot shows the *within-person* spread - the cloud
    an enrolled template lives in. `samples/gate-frame-transformed.jpg` is the same
    person photographed at -7° and quality 72, the frame the gate test treats as a
    probe.

    **Real identities:** drop consented folders at
    `samples/identities/<name>/*.jpg` and they are used instead of the synthetic
    variations. Those images never leave this machine.
    """),
    code("""
    def _variants(image, prefix: str):
        \"\"\"Small, deterministic pose/exposure/codec changes of one capture.\"\"\"
        import cv2
        height, width = image.shape[:2]
        yield f"{prefix} | original", image
        for angle in (-12, -7, 7, 12):
            matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
            warped = cv2.warpAffine(image, matrix, (width, height),
                                    borderValue=(0, 0, 0))
            yield f"{prefix} | rot {angle:+d} deg", warped
        for factor in (0.78, 1.18):
            lit = np.clip(image.astype(np.float32) * factor, 0, 255).astype(np.uint8)
            yield f"{prefix} | exposure x{factor:.2f}", lit
        yield f"{prefix} | mirror", cv2.flip(image, 1)
        for quality in (55, 85):
            ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if ok:
                yield f"{prefix} | jpeg q{quality}", cv2.imdecode(buffer, cv2.IMREAD_COLOR)

    def _embed_images(pipeline, image, prefix: str, group: str) -> list[dict]:
        from vision.pipeline import AmbiguousFrame, NoFaceDetected
        found = []
        for capture, frame in _variants(image, prefix):
            try:
                analysis = pipeline.analyse(frame)
            except (NoFaceDetected, AmbiguousFrame, ValueError):
                continue
            found.append({
                "identity": "sample subject",
                "person_id": None,
                "capture": capture,
                "group": group,
                "vector": np.asarray(analysis.embedding, dtype=np.float32),
                "origin": "vision pipeline",
            })
        return found

    def load_from_vision(limit: int = MAX_POINTS) -> list[dict]:
        import cv2
        from vision import models as vision_models
        from vision.pipeline import FacePipeline

        identity_dir = ROOT / "samples" / "identities"
        if identity_dir.exists() and any(identity_dir.glob("*/*")):
            sources = [(p.stem, cv2.imread(str(p)))
                       for p in sorted(identity_dir.glob("*/*"))
                       if p.suffix.lower() in {".jpg", ".jpeg", ".png"}]
            grouped = {}
            for name, image in sources:
                if image is not None:
                    grouped.setdefault(name, []).append(image)
            if not vision_models.pipeline_ready():
                print("Model weights missing - run: python -m vision.models --fetch")
                return []
            pipeline = FacePipeline.from_models(det_size=(480, 480))
            records = []
            for name, images in grouped.items():
                for index, image in enumerate(images, start=1):
                    records.extend(_embed_images(pipeline, image, f"{name} #{index}", name))
            return records[:limit]

        sample_paths = [ROOT / "samples" / "face.jpg",
                        ROOT / "samples" / "gate-frame-transformed.jpg"]
        sample_paths = [p for p in sample_paths if p.exists()]
        if not sample_paths:
            return []
        if not vision_models.pipeline_ready():
            print("Model weights missing - run: python -m vision.models --fetch")
            return []

        pipeline = FacePipeline.from_models(det_size=(480, 480))
        records = []
        for path in sample_paths:
            image = cv2.imread(str(path))
            if image is None:
                continue
            records.extend(_embed_images(pipeline, image, path.name, path.name))
        print(f"{len(records)} embeddings built from {len(sample_paths)} sample file(s)")
        return records[:limit]

    def load_synthetic(limit: int = MAX_POINTS) -> list[dict]:
        \"\"\"Clearly-labelled concept data, only when no weights exist here.\"\"\"
        rng = np.random.default_rng(42)
        bundles = []
        for index, group in enumerate(("identity A", "identity B", "identity C")):
            anchor = rng.normal(size=512)
            anchor = anchor / np.linalg.norm(anchor)
            for j in range(12):
                point = anchor + rng.normal(scale=0.18, size=512)
                point = point / np.linalg.norm(point)
                bundles.append({
                    "identity": group,
                    "person_id": None,
                    "capture": f"synthetic capture {j + 1}",
                    "group": group,
                    "vector": point.astype(np.float32),
                    "origin": "synthetic (not a real face)",
                })
        print("USING SYNTHETIC VECTORS - concept only, not a real face embedding")
        return bundles[:limit]

    if not records:
        records = load_from_vision()
    if not records:
        records = load_synthetic()

    print(f"\\n{len(records)} points ready")
    print("first capture:", records[0]["capture"], "|", records[0]["origin"])
    """),
    md("""
    ## 3. 512 dimensions → 3

    Each vector is L2-normalised first, because ArcFace matching is a cosine angle
    (direction, not length). Then:

    - **PCA** (always available) finds the three orthogonal directions of greatest
      variance. Fast, deterministic, exactly reproducible.
    - **UMAP** (if installed) keeps local neighbourhoods better, which usually makes
      per-person clusters cleaner. It is slower and stochastic.

    Set `FACEGATE_3D_PROJECTION=pca` or `umap`, or leave `auto`.
    """),
    code("""
    def normalise(matrix: np.ndarray) -> np.ndarray:
        matrix = np.asarray(matrix, dtype=np.float64)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0.0] = 1.0
        return matrix / norms

    def project_3d(vectors: np.ndarray, method: str = PROJECTION):
        x = normalise(vectors)
        if len(x) < 2:
            return np.zeros((len(x), 3)), "none"
        if len(x) < 4:
            method = "pca"          # UMAP needs more neighbours than points here
        method = method.lower()
        if method in {"auto", "umap"} and HAS_UMAP:
            import umap
            reducer = umap.UMAP(n_components=3,
                                n_neighbors=max(2, min(15, len(x) - 1)),
                                min_dist=0.1, random_state=42)
            return reducer.fit_transform(x), "UMAP"
        if method == "umap" and not HAS_UMAP:
            print("UMAP not installed; falling back to PCA")
        from sklearn.decomposition import PCA
        components = min(3, len(x), x.shape[1])
        result = PCA(n_components=components, random_state=42).fit_transform(x)
        if components < 3:
            result = np.pad(result, ((0, 0), (0, 3 - components)))
        return result, "PCA"

    vectors = np.asarray([record["vector"] for record in records])
    coords, projection_name = project_3d(vectors)
    print("projection:", projection_name, "| shape:", coords.shape)
    """),
    md("""
    ## 4. The gallery in 3D

    Every dot is one 512-d embedding. Colour groups a person (or, for the sample
    fallback, which capture set the point came from). Hover to read the capture;
    drag to rotate. Two points close together have a **high cosine similarity** -
    that is the same number the gate compares against the 0.42 threshold.

    When real templates are loaded, each person should form their own cloud and the
    clouds should sit apart from each other.
    """),
    code("""
    def scatter_3d(records, coords, projection_name, probe_index=None):
        groups = list(dict.fromkeys(record["group"] for record in records))
        palette = ["#2f6fed", "#e0563f", "#2f9e6a", "#9b5de5", "#e0a13f",
                   "#3fb5c9", "#c93f8f", "#6b7280"]

        if HAS_PLOTLY:
            import plotly.graph_objects as go
            figure = go.Figure()
            for position, group in enumerate(groups):
                rows = [i for i, r in enumerate(records) if r["group"] == group]
                figure.add_trace(go.Scatter3d(
                    x=coords[rows, 0], y=coords[rows, 1], z=coords[rows, 2],
                    mode="markers", name=group,
                    marker={"size": 5, "color": palette[position % len(palette)],
                            "opacity": 0.85},
                    text=[records[i]["capture"] for i in rows],
                    hovertemplate="%{text}<extra>" + group + "</extra>",
                ))
            if probe_index is not None:
                figure.add_trace(go.Scatter3d(
                    x=[coords[probe_index, 0]], y=[coords[probe_index, 1]],
                    z=[coords[probe_index, 2]], mode="markers", name="probe",
                    marker={"size": 11, "color": "#111111", "symbol": "diamond"},
                    text=[records[probe_index]["capture"]],
                    hovertemplate="PROBE: %{text}<extra></extra>",
                ))
            figure.update_layout(
                height=640, margin={"l": 0, "r": 0, "t": 40, "b": 0},
                title=f"pgvector gallery projected to 3D ({projection_name})",
                scene={"xaxis_title": "component 1",
                       "yaxis_title": "component 2",
                       "zaxis_title": "component 3"},
                legend={"title": "identity / capture set"},
            )
            figure.show()
            return

        import matplotlib.pyplot as plt
        figure = plt.figure(figsize=(10, 8))
        axes = figure.add_subplot(111, projection="3d")
        for position, group in enumerate(groups):
            rows = [i for i, r in enumerate(records) if r["group"] == group]
            colour = palette[position % len(palette)]
            axes.scatter(coords[rows, 0], coords[rows, 1], coords[rows, 2],
                         s=28, alpha=0.8, label=group, color=colour)
        if probe_index is not None:
            axes.scatter(*coords[probe_index], s=160, marker="D",
                         color="#111111", label="probe", depthshade=False)
        axes.set_xlabel("component 1")
        axes.set_ylabel("component 2")
        axes.set_zlabel("component 3")
        axes.set_title(f"pgvector gallery projected to 3D ({projection_name})")
        axes.legend(loc="best", fontsize=8)
        plt.tight_layout()
        plt.show()

    scatter_3d(records, coords, projection_name)
    """),
    md("""
    ## 5. A probe, and why 3D is only a picture

    Pick one capture as the probe, score it against every stored vector with the
    **full 512-d cosine**, and show the ranking the gate would act on. The 3D
    projection may place a correct match a little further away than a wrong one -
    that is the information PCA/UMAP throws away. The ranking below does not.

    In the sample fallback the probe is `gate-frame-transformed.jpg` (same person,
    worse camera); in a database run it is the last template.
    """),
    code("""
    def cosine_rank(probe: np.ndarray, gallery: np.ndarray):
        probe = normalise(probe.reshape(1, -1))[0]
        scores = normalise(gallery) @ probe
        order = np.argsort(-scores)
        return order, scores

    probe_index = next(
        (i for i, r in enumerate(records) if "transformed" in r["capture"].lower()),
        len(records) - 1)
    order, scores = cosine_rank(records[probe_index]["vector"], vectors)

    print(f"probe: {records[probe_index]['capture']}  ({records[probe_index]['origin']})")
    print("top matches by cosine over all 512 dimensions:")
    shown = 0
    for index in order:
        if index == probe_index:
            continue
        record = records[index]
        print(f"  {scores[index]:.4f}  {record['identity']}  |  {record['capture']}")
        shown += 1
        if shown == 6:
            break
    print(f"\\nthreshold allow >= 0.42 and margin >= 0.05 (backend/app/domain/policy.py)")
    """),
    code("""
    import matplotlib.pyplot as plt

    HEATMAP_MAX = 40
    similarity = normalise(vectors) @ normalise(vectors).T
    if len(records) > HEATMAP_MAX:
        keep = list(range(HEATMAP_MAX))
        similarity = similarity[np.ix_(keep, keep)]
        shown_records = [records[i] for i in keep]
        title = (f"512-d cosine similarity — first {HEATMAP_MAX} of "
                 f"{len(records)} points (the real measurement)")
    else:
        shown_records = records
        title = "512-d cosine similarity — the real measurement"
    short = [record["capture"][:22] for record in shown_records]

    figure, axes = plt.subplots(figsize=(9, 8))
    image = axes.imshow(similarity, cmap="viridis", vmin=0.0, vmax=1.0)
    axes.set_title(title)
    axes.set_xticks(range(len(short)))
    axes.set_yticks(range(len(short)))
    axes.set_xticklabels(short, rotation=90, fontsize=6)
    axes.set_yticklabels(short, fontsize=6)
    figure.colorbar(image, ax=axes, fraction=0.046, pad=0.04, label="cosine")
    plt.tight_layout()
    plt.show()
    """),
    md("""
    ## 6. What pgvector actually runs

    The table and index from `db/schema.sql`:

    ```sql
    CREATE EXTENSION IF NOT EXISTS vector;

    CREATE TABLE face_template (
        ...
        embedding        vector(512) NOT NULL,
        template_sha256  text NOT NULL UNIQUE,
        status           text NOT NULL DEFAULT 'active'
                         CHECK (status IN ('active', 'retired', 'revoked'))
    );

    -- Approximate nearest neighbours by cosine, at 512 dimensions.
    CREATE INDEX face_template_embedding_hnsw
        ON face_template USING hnsw (embedding vector_cosine_ops);
    ```

    The repository's search in `backend/app/store/postgres.py` is:

    ```sql
    SELECT person_id, 1 - (embedding <=> CAST(:vec AS vector)) AS score
    FROM face_template
    WHERE status = 'active'
    ORDER BY embedding <=> CAST(:vec AS vector)
    LIMIT :k;
    ```

    `<=>` is cosine distance, so `1 - distance` is cosine similarity. The HNSW
    index makes that `ORDER BY ... LIMIT` fast without scanning every template -
    which is the whole point of a vector database. The 3D plot above is a
    visualisation of the same vectors; the index and the decision never leave 512
    dimensions.
    """),
    md("""
    ### Reading the picture

    - **Tight cloud per person** — the embedding is stable across pose, exposure and
      JPEG quality. That is why an enrolled template can verify a different capture.
    - **Clouds far apart** — different people; cosine between them is low.
    - **Probe between clouds / near the edge** — the case the margin rule sends to
      `review` rather than auto-admitting (`backend/app/domain/policy.py`).
    - **Projection distortion** — clusters can look close in 3D while their 512-d
      cosine is well below the threshold. Trust the numbers in section 5, not the
      visual distance.

    The in-memory store (`FACEGATE_STORE=memory`) has no pgvector: it L2-normalises
    on insert and uses a plain dot product. Same math, no index - which is why the
    demo needs no database and the production path needs PostgreSQL 16 + pgvector.
    """),
]


def build():
    notebook = {
        "cells": CELLS,
        "metadata": {
            "kernelspec": {"name": "python3", "display_name": "Python 3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }

    for i, cell in enumerate(CELLS):
        cell["id"] = f"cell-{i}"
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
