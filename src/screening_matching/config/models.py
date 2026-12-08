"""Danh mục model GGUF đọc từ ``configs/models.toml``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from screening_matching.config.toml_io import ConfigError, read_toml
from screening_matching.typed_mapping import Mapping, get_bool, get_str, get_table


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Một model GGUF được ghim phiên bản.

    Attributes:
        model_id: Khóa định danh trong ``models.toml``.
        family: Họ model (để chọn model sinh dữ liệu khác họ).
        repo: Repo Hugging Face nguồn.
        revision: Commit của repo tại thời điểm ghim.
        relative_path: Đường dẫn file tính từ ``models_dir``.
        sha256: Hash mong đợi của file.
        quant: Kiểu lượng tử hóa.
        reasoning: Model có chế độ thinking hay không.
    """

    model_id: str
    family: str
    repo: str
    revision: str
    relative_path: str
    sha256: str
    quant: str
    reasoning: bool

    def path(self, models_dir: Path) -> Path:
        """Đường dẫn tuyệt đối của file model.

        Args:
            models_dir: Thư mục gốc chứa model.

        Returns:
            Đường dẫn tới file GGUF.
        """
        return models_dir / self.relative_path


def load_models(path: Path) -> dict[str, ModelSpec]:
    """Đọc toàn bộ danh mục model.

    Args:
        path: Đường dẫn ``models.toml``.

    Returns:
        Ánh xạ ``model_id`` → ``ModelSpec``.
    """
    models = get_table(read_toml(path), "models")
    return {model_id: _parse_model(model_id, models) for model_id in models}


def get_model(models: dict[str, ModelSpec], model_id: str) -> ModelSpec:
    """Lấy một model theo id, báo lỗi rõ ràng nếu không có.

    Args:
        models: Danh mục đã đọc.
        model_id: Id cần lấy.

    Returns:
        Model tương ứng.

    Raises:
        ConfigError: Nếu id không có trong danh mục.
    """
    if model_id not in models:
        msg = f"model '{model_id}' không có trong configs/models.toml"
        raise ConfigError(msg)
    return models[model_id]


def _parse_model(model_id: str, models: Mapping) -> ModelSpec:
    """Chuyển một bảng TOML thành ``ModelSpec``."""
    table = get_table(models, model_id)
    return ModelSpec(
        model_id=model_id,
        family=get_str(table, "family"),
        repo=get_str(table, "repo"),
        revision=get_str(table, "revision"),
        relative_path=get_str(table, "relative_path"),
        sha256=get_str(table, "sha256").lower(),
        quant=get_str(table, "quant"),
        reasoning=get_bool(table, "reasoning"),
    )
