"""Cache key của bước trích xuất và chuẩn hóa (SPEC §4F).

Tokenizer và chat template nằm trong file GGUF, nên ``model_sha256`` đã bao trùm chúng; không
băm riêng.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from screening_matching.config.runtime import SamplingParams
from screening_matching.repro.hashing import combine_keys, sha256_json


@dataclass(frozen=True, slots=True)
class ExtractIdentity:
    """Mọi thứ quyết định output của bước trích xuất.

    Attributes:
        model_sha256: sha256 file GGUF (gồm tokenizer và chat template).
        quant: Lượng tử.
        prompt_sha256: sha256 system prompt đã render (gồm schema và ví dụ).
        schema_sha256: sha256 schema ép định dạng, hoặc ``"none"`` khi tắt grammar.
        sampling: Tham số sampling.
        engine_commit: Commit llama.cpp.
        mode: ``audit`` hoặc ``throughput``.
    """

    model_sha256: str
    quant: str
    prompt_sha256: str
    schema_sha256: str
    sampling: SamplingParams
    engine_commit: str
    mode: str

    def digest(self) -> str:
        """Hash của toàn bộ cấu hình trích xuất.

        Returns:
            Chuỗi hex 64 ký tự.
        """
        return sha256_json(asdict(self))


def extract_key(text_key: str, identity: ExtractIdentity) -> str:
    """``extract_key = H(text_key, cấu hình trích xuất)``.

    Args:
        text_key: Key của bước parse.
        identity: Cấu hình trích xuất.

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return combine_keys(text_key, identity.digest())


def norm_key(extract_key_value: str, normalizer_digest: str) -> str:
    """``norm_key = H(extract_key, alias, skills_master, model embedding, ngưỡng)``.

    Args:
        extract_key_value: Key của bước trích xuất (hoặc của IR oracle).
        normalizer_digest: Hash cấu hình chuẩn hóa (``normalizer_digest``).

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return combine_keys(extract_key_value, normalizer_digest)
