"""Runtime settings.

Everything is environment driven so the same image runs in demo mode (no
database) and against PostgreSQL. See backend/.env.example.
"""

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    app_env: str = field(default_factory=lambda: os.getenv("FACEGATE_ENV", "dev"))

    # "memory" keeps the whole API runnable with no database at all, which is
    # what the tests and the demo use. "postgres" talks to db/schema.sql.
    store: str = field(default_factory=lambda: os.getenv("FACEGATE_STORE", "memory"))
    # psycopg (sync) is the driver the repository uses; asyncpg would need an
    # async engine the store layer deliberately does not have.
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL", "postgresql+psycopg://facegate:facegate@localhost:5432/facegate"
        )
    )

    jwt_secret: str = field(default_factory=lambda: os.getenv("FACEGATE_JWT_SECRET", ""))
    jwt_alg: str = field(default_factory=lambda: os.getenv("FACEGATE_JWT_ALG", "HS256"))
    access_token_ttl_s: int = field(default_factory=lambda: int(os.getenv("FACEGATE_ACCESS_TTL", "600")))

    embedding_dim: int = 512
    default_threshold: float = field(default_factory=lambda: _float("FACEGATE_THRESHOLD", 0.42))
    default_margin: float = field(default_factory=lambda: _float("FACEGATE_MARGIN", 0.05))
    default_pad_threshold: float = field(default_factory=lambda: _float("FACEGATE_PAD_THRESHOLD", 0.60))
    require_active_challenge: bool = field(
        default_factory=lambda: _bool("FACEGATE_REQUIRE_CHALLENGE", True)
    )

    min_quality: float = field(default_factory=lambda: _float("FACEGATE_MIN_QUALITY", 0.50))
    max_request_bytes: int = field(default_factory=lambda: int(os.getenv("FACEGATE_MAX_BODY", "10485760")))
    # One request carries a whole enrolment batch (20-30 photos), so the batch
    # route needs a larger ceiling than a single frame. Kept separate so the
    # ordinary endpoints keep their 10 MB DoS guard.
    max_batch_bytes: int = field(
        default_factory=lambda: int(os.getenv("FACEGATE_MAX_BATCH_BODY", "67108864")))

    # Vision
    vision_enabled: bool = field(default_factory=lambda: _bool("FACEGATE_VISION", True))
    # 480 measured the same face at the same box size as 640 on the sample set,
    # 1.5x faster; 320 starts costing landmark precision. Override per gate.
    det_size: tuple[int, int] = field(
        default_factory=lambda: (_int("FACEGATE_DET_SIZE", 480),) * 2
    )
    det_threshold: float = field(default_factory=lambda: _float("FACEGATE_DET_THRESHOLD", 0.5))
    pad_model_path: str = field(default_factory=lambda: os.getenv("FACEGATE_PAD_MODEL", ""))
    # Static MiniFASNet export contract. Exports differ in input size and class
    # order, so both are configuration rather than assumptions.
    pad_input_size: int = field(default_factory=lambda: _int("FACEGATE_PAD_INPUT", 80))
    pad_real_index: int = field(default_factory=lambda: _int("FACEGATE_PAD_REAL_INDEX", 1))
    pad_margin: float = field(default_factory=lambda: _float("FACEGATE_PAD_MARGIN", 2.7))
    # Active challenge: the server measures the head turn between two frames.
    challenge_min_yaw_deg: float = field(
        default_factory=lambda: _float("FACEGATE_CHALLENGE_YAW", 8.0))
    challenge_min_similarity: float = field(
        default_factory=lambda: _float("FACEGATE_CHALLENGE_COSINE", 0.30))
    # "strict" refuses to auto-allow without a PAD score; "dev" bypasses it in dev only.
    liveness_mode: str = field(default_factory=lambda: os.getenv("FACEGATE_LIVENESS_MODE", "strict"))

    # Where retained enrolment photos are written. Empty means backend/var/samples,
    # resolved in services/image_store.py. Only the enrolment roles can read them
    # back, and a photo is deleted with its sample row.
    image_dir: str = field(default_factory=lambda: os.getenv("FACEGATE_IMAGE_DIR", ""))

    def validate(self) -> None:
        if self.app_env != "dev" and not self.jwt_secret:
            raise RuntimeError("FACEGATE_JWT_SECRET must be set outside dev")
        if self.store == "postgres" and "+asyncpg" in self.database_url:
            raise RuntimeError(
                "DATABASE_URL must use the sync driver, e.g. postgresql+psycopg://...")
        if self.store not in {"memory", "postgres"}:
            raise RuntimeError(f"unknown store: {self.store}")
        if not 0 < self.default_threshold < 1:
            raise RuntimeError("threshold must be between 0 and 1")
        if self.liveness_mode not in {"strict", "dev"}:
            raise RuntimeError("FACEGATE_LIVENESS_MODE must be strict or dev")
        if self.liveness_mode == "dev" and self.app_env != "dev":
            raise RuntimeError("the liveness dev bypass is only allowed when FACEGATE_ENV=dev")
        if self.pad_real_index < 0:
            raise RuntimeError("FACEGATE_PAD_REAL_INDEX must be zero or greater")
        if not 0 < self.challenge_min_yaw_deg <= 45:
            raise RuntimeError("FACEGATE_CHALLENGE_YAW must be between 0 and 45 degrees")
        if not 0 <= self.challenge_min_similarity <= 1:
            raise RuntimeError("FACEGATE_CHALLENGE_COSINE must be between 0 and 1")


settings = Settings()
