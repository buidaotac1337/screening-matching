"""Kiểm tra file model trên đĩa khớp với sha256 được ghim."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from screening_matching.config.models import ModelSpec
from screening_matching.repro.hashing import sha256_file


class ModelIntegrityError(RuntimeError):
    """File model thiếu hoặc sha256 không khớp với cấu hình."""


@dataclass(frozen=True, slots=True)
class ModelCheck:
    """Kết quả kiểm tra một file model.

    Attributes:
        model_id: Id model trong ``models.toml``.
        path: Đường dẫn file đã kiểm tra.
        size_bytes: Kích thước file.
        sha256: Hash thực tế của file.
        matches_pin: Hash thực tế có khớp hash được ghim hay không.
    """

    model_id: str
    path: Path
    size_bytes: int
    sha256: str
    matches_pin: bool


def check_model(spec: ModelSpec, models_dir: Path) -> ModelCheck:
    """Băm file model và so với sha256 được ghim.

    Args:
        spec: Model cần kiểm tra.
        models_dir: Thư mục gốc chứa model.

    Returns:
        Kết quả kiểm tra.

    Raises:
        ModelIntegrityError: Nếu file không tồn tại.
    """
    path = spec.path(models_dir)
    if not path.is_file():
        msg = f"thiếu file model {path} (repo {spec.repo}@{spec.revision})"
        raise ModelIntegrityError(msg)
    actual = sha256_file(path)
    return ModelCheck(
        model_id=spec.model_id,
        path=path,
        size_bytes=path.stat().st_size,
        sha256=actual,
        matches_pin=actual == spec.sha256,
    )


def require_verified(spec: ModelSpec, models_dir: Path) -> ModelCheck:
    """Kiểm tra model và dừng nếu hash không khớp.

    Args:
        spec: Model cần kiểm tra.
        models_dir: Thư mục gốc chứa model.

    Returns:
        Kết quả kiểm tra (luôn ``matches_pin=True``).

    Raises:
        ModelIntegrityError: Nếu file thiếu hoặc hash lệch.
    """
    result = check_model(spec, models_dir)
    if not result.matches_pin:
        msg = f"sha256 của {result.path} không khớp configs/models.toml"
        raise ModelIntegrityError(msg)
    return result
