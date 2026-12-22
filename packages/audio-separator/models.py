"""Pinned model specs, SHA-256 verification, staging, and separation API.

Every model weight and YAML config used by ``audio-separator`` is declared in
:data:`MODELS` with its exact byte size, SHA-256 digest, and ``MIT`` license.
No function in this module downloads weights: ``verify_model_files`` rejects
missing, resized, or tampered files, and ``separate_stems`` blocks
``download_file_if_not_exists`` before invoking ``Separator``.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LICENSE_SPDX = "MIT"
HASH_CHUNK_BYTES = 1024 * 1024
ALLOWED_OUTPUT_FORMATS = ("wav", "flac")
DEFAULT_MODEL_FOR_STEMS: dict[int, str] = {
    2: "bs-roformer",
    4: "htdemucs",
    6: "htdemucs-6s",
}


class ModelVerificationError(RuntimeError):
    """Raised when a model is unpinned, missing, tampered, or tries to download."""


@dataclass(frozen=True)
class ModelFileSpec:
    """One pinned weight or configuration file belonging to a model."""

    model_id: str
    filename: str
    bytes: int
    sha256: str
    license: str = LICENSE_SPDX


@dataclass(frozen=True)
class ModelSpec:
    """A pinned stem-separation model family and its expected outputs."""

    key: str
    stems: int
    stem_names: tuple[str, ...]
    primary_filename: str
    files: tuple[ModelFileSpec, ...]
    license: str = LICENSE_SPDX


@dataclass(frozen=True)
class SeparationOptions:
    """Optional settings for :func:`separate_stems`."""

    output_format: str = "wav"
    stage_root: Path | None = None
    separator_cls: type[Any] | None = None
    check_hash: bool = True


MODELS: dict[str, ModelSpec] = {
    "bs-roformer": ModelSpec(
        key="bs-roformer",
        stems=2,
        stem_names=("vocals", "instrumental"),
        primary_filename="model_bs_roformer_ep_317_sdr_12.9755.ckpt",
        files=(
            ModelFileSpec(
                model_id="bs-ckpt",
                filename="model_bs_roformer_ep_317_sdr_12.9755.ckpt",
                bytes=639331213,
                sha256="5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa",
            ),
            ModelFileSpec(
                model_id="bs-yaml",
                filename="model_bs_roformer_ep_317_sdr_12.9755.yaml",
                bytes=2273,
                sha256="2bfdd16c656bd9519aba757cc4f8834b7ede675eb1e00ec4772d74ae1c41af7f",
            ),
        ),
    ),
    "mel-band-roformer": ModelSpec(
        key="mel-band-roformer",
        stems=2,
        stem_names=("vocals", "instrumental"),
        primary_filename="model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt",
        files=(
            ModelFileSpec(
                model_id="mel-ckpt",
                filename="model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt",
                bytes=1007816988,
                sha256="21b9d0958e35b8ebfbe2afe69bbd5444e5ffe2f5d80ae0d583b833d2f3c0d139",
            ),
            ModelFileSpec(
                model_id="mel-yaml",
                filename="model_mel_band_roformer_ep_3005_sdr_11.4360.yaml",
                bytes=1794,
                sha256="d9b083b48dfdd0bd10f8a29a9c18777b0419496d938827f48a1db31bf0193aa3",
            ),
        ),
    ),
    "htdemucs": ModelSpec(
        key="htdemucs",
        stems=4,
        stem_names=("drums", "bass", "other", "vocals"),
        primary_filename="htdemucs.yaml",
        files=(
            ModelFileSpec(
                model_id="h4-yaml",
                filename="htdemucs.yaml",
                bytes=21,
                sha256="239c445d0b14454d541ad8bd9bb271c9e536d267e8a4625208744cbb2e7bb66c",
            ),
            ModelFileSpec(
                model_id="h4-th",
                filename="955717e8-8726e21a.th",
                bytes=84141911,
                sha256="8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4",
            ),
        ),
    ),
    "htdemucs-6s": ModelSpec(
        key="htdemucs-6s",
        stems=6,
        stem_names=("drums", "bass", "other", "vocals", "guitar", "piano"),
        primary_filename="htdemucs_6s.yaml",
        files=(
            ModelFileSpec(
                model_id="h6-yaml",
                filename="htdemucs_6s.yaml",
                bytes=21,
                sha256="207405151270af8fd81c2373c25d27950916682ac91dca7884a11ce13dad6f58",
            ),
            ModelFileSpec(
                model_id="h6-th",
                filename="5c90dfd2-34c22ccb.th",
                bytes=54996327,
                sha256="34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd",
            ),
        ),
    ),
}


def all_model_ids() -> tuple[str, ...]:
    """Return all pinned model file ids in declaration order."""
    return tuple(file_spec.model_id for spec in MODELS.values() for file_spec in spec.files)


def resolve_model(stems: str | int, model: str | None = None) -> ModelSpec:
    """Resolve and validate the pinned :class:`ModelSpec` for ``stems`` and ``model``."""
    try:
        stem_count = int(stems)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"stems must be 2, 4, or 6, got {stems!r}") from exc
    if stem_count not in DEFAULT_MODEL_FOR_STEMS:
        raise ValueError(f"stems must be 2, 4, or 6, got {stem_count}")
    chosen = (model or "").strip() or DEFAULT_MODEL_FOR_STEMS[stem_count]
    spec = MODELS.get(chosen)
    if spec is None:
        raise ModelVerificationError(f"unpinned or unknown model: {chosen!r}")
    if spec.stems != stem_count:
        raise ValueError(
            f"model {chosen!r} produces {spec.stems} stems, cannot satisfy stems={stem_count}"
        )
    return spec


def sha256_file(path: Path) -> str:
    """Compute the lowercase hexadecimal SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def verify_model_files(
    spec: ModelSpec,
    resolver: Callable[[str], Path],
    *,
    check_hash: bool = True,
) -> dict[str, Path]:
    """Verify exact byte size and SHA-256 for every file in ``spec`` without downloading."""
    verified: dict[str, Path] = {}
    for file_spec in spec.files:
        try:
            path = Path(resolver(file_spec.model_id))
        except KeyError as exc:
            raise ModelVerificationError(
                f"pinned model file {file_spec.model_id!r} is missing from request"
            ) from exc
        if not path.is_file():
            raise ModelVerificationError(
                f"{file_spec.model_id} ({path}): file is missing; run facet pull audio-separator"
            )
        actual_bytes = path.stat().st_size
        if actual_bytes != file_spec.bytes:
            raise ModelVerificationError(
                f"{file_spec.model_id} ({path}): size mismatch "
                f"(expected {file_spec.bytes} bytes, got {actual_bytes})"
            )
        if check_hash:
            actual_hash = sha256_file(path)
            if actual_hash != file_spec.sha256:
                raise ModelVerificationError(
                    f"{file_spec.model_id} ({path}): sha256 mismatch "
                    f"(expected {file_spec.sha256}, got {actual_hash})"
                )
        verified[file_spec.filename] = path
    return verified


def _link_or_copy(src: Path, dest: Path) -> None:
    """Link ``src`` to ``dest`` (replacing stale entries), falling back to copy."""
    if dest.is_symlink() or dest.is_file():
        if dest.is_symlink() and dest.resolve() == src.resolve():
            return
        dest.unlink()
    try:
        os.symlink(src.resolve(), dest)
    except OSError:
        shutil.copy2(src, dest)


def stage_verified_model(
    spec: ModelSpec,
    verified: Mapping[str, Path],
    stage_dir: Path,
) -> Path:
    """Stage verified files side by side under ``stage_dir`` for ``Separator``."""
    stage_dir.mkdir(parents=True, exist_ok=True)
    for file_spec in spec.files:
        src = verified.get(file_spec.filename)
        if src is None:
            raise ModelVerificationError(
                f"cannot stage {spec.key}: verified file {file_spec.filename!r} is missing"
            )
        _link_or_copy(src, stage_dir / file_spec.filename)
    return stage_dir / spec.primary_filename


def _deny_download(*args: Any, **kwargs: Any) -> Any:
    raise ModelVerificationError(
        f"silent download blocked for unpinned model artifact (args={args!r}, kwargs={kwargs!r})"
    )


@contextlib.contextmanager
def _block_downloads(separator: Any) -> Iterator[None]:
    """Block ``download_file_if_not_exists`` on both instance and class."""
    cls = type(separator)
    has_instance_dict = hasattr(separator, "__dict__")
    in_instance = has_instance_dict and "download_file_if_not_exists" in separator.__dict__
    orig_instance = separator.__dict__.get("download_file_if_not_exists") if in_instance else None
    has_class_attr = hasattr(cls, "download_file_if_not_exists")
    in_class = "download_file_if_not_exists" in cls.__dict__
    orig_class = cls.__dict__.get("download_file_if_not_exists")
    if has_instance_dict:
        separator.download_file_if_not_exists = _deny_download
    if has_class_attr:
        cls.download_file_if_not_exists = _deny_download
    try:
        yield
    finally:
        if has_instance_dict:
            if in_instance:
                separator.__dict__["download_file_if_not_exists"] = orig_instance
            else:
                separator.__dict__.pop("download_file_if_not_exists", None)
        if has_class_attr:
            if in_class:
                cls.download_file_if_not_exists = orig_class
            else:
                delattr(cls, "download_file_if_not_exists")


def _custom_output_names(spec: ModelSpec, output_name: str) -> dict[str, str]:
    """Map Separator stem keys to deterministic ``<name>-<stem>`` base names."""
    return {stem.capitalize(): f"{output_name}-{stem}" for stem in spec.stem_names}


def _explicit_stem_label(
    path: Path,
    known_stems: Sequence[str],
    used: set[str],
) -> str | None:
    """Return an explicit canonical stem match for ``path``, or ``None``."""
    lower = path.stem.lower()
    if "instrumental" in known_stems and "instrumental" not in used and "(no vocals)" in lower:
        return "instrumental"
    for candidate in known_stems:
        if candidate in used:
            continue
        if f"({candidate})" in lower or re.search(rf"(?:^|[^a-z0-9]){candidate}$", lower):
            return candidate
    return None


def _assign_stem_labels(
    resolved: Sequence[Path],
    known_stems: Sequence[str],
) -> list[str]:
    """Assign canonical stem labels in two passes so unmatched files cannot swap matches."""
    labels: list[str | None] = [None] * len(resolved)
    used: set[str] = set()
    for index, src in enumerate(resolved):
        matched = _explicit_stem_label(src, known_stems, used)
        if matched is not None:
            labels[index] = matched
            used.add(matched)
    remaining = [candidate for candidate in known_stems if candidate not in used]
    rem_iter = iter(remaining)
    return [label if label is not None else next(rem_iter) for label in labels]


def _collect_outputs(
    raw_outputs: Sequence[str | os.PathLike[str]],
    raw_dir: Path,
    output_dir: Path,
    spec: ModelSpec,
    output_name: str,
    fmt: str,
) -> list[Path]:
    """Verify exact stem count and move outputs to ``<output_name>-<stem>.<fmt>``."""
    resolved = [
        Path(item) if Path(item).is_absolute() else raw_dir / Path(item) for item in raw_outputs
    ]
    if len(resolved) != spec.stems:
        raise ModelVerificationError(
            f"{spec.key} returned {len(resolved)} stem(s), expected {spec.stems}"
        )
    for src in resolved:
        if not src.is_file():
            raise ModelVerificationError(f"{spec.key} reported missing output file: {src}")
    labels = _assign_stem_labels(resolved, spec.stem_names)
    output_dir.mkdir(parents=True, exist_ok=True)
    placed: dict[str, Path] = {}
    for src, label in zip(resolved, labels, strict=True):
        dest = output_dir / f"{output_name}-{label}.{fmt}"
        shutil.move(str(src), str(dest))
        placed[label] = dest
    return [placed[label] for label in spec.stem_names if label in placed]


def _load_separator_cls(separator_cls: type[Any] | None) -> type[Any]:
    if separator_cls is not None:
        return separator_cls
    mod = importlib.import_module("audio_separator.separator")
    cls: type[Any] = mod.Separator
    return cls


def separate_stems(
    audio_path: Path,
    output_dir: Path,
    output_name: str,
    model_paths: Callable[[str], Path],
    *,
    stems: str | int = 2,
    model: str | None = None,
    options: SeparationOptions | None = None,
) -> list[Path]:
    """Separate ``audio_path`` into verified stems under ``output_dir``."""
    opts = options or SeparationOptions()
    fmt = opts.output_format.lower()
    if fmt not in ALLOWED_OUTPUT_FORMATS:
        raise ValueError(f"output-format must be one of {ALLOWED_OUTPUT_FORMATS}, got {fmt!r}")
    spec = resolve_model(stems, model)
    verified = verify_model_files(spec, model_paths, check_hash=opts.check_hash)
    cls = _load_separator_cls(opts.separator_cls)
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        stage_dir = (opts.stage_root / spec.key) if opts.stage_root else (tmp / "models" / spec.key)
        stage_verified_model(spec, verified, stage_dir)
        raw_out = tmp / "raw_stems"
        raw_out.mkdir(parents=True, exist_ok=True)
        separator = cls(
            model_file_dir=str(stage_dir),
            output_dir=str(raw_out),
            output_format=fmt.upper(),
        )
        with _block_downloads(separator):
            separator.load_model(model_filename=spec.primary_filename)
            raw_outputs = separator.separate(
                str(audio_path),
                _custom_output_names(spec, output_name),
            )
        return _collect_outputs(raw_outputs, raw_out, output_dir, spec, output_name, fmt)
