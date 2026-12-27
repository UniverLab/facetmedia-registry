"""The Cohere Transcribe 2 engine: decode, transcribe and align on CPU with transformers.

Heavy imports (``av``, ``numpy``, ``torch``, ``transformers``) happen inside the
functions, so the runner's pure side and its doctor import cleanly even when
the environment is broken. Everything runs in float32 on the CPU; no CUDA is
ever imported.

``transcribe`` decodes the clip with the model's own prompt (language and
transcript mode) and times its words from the alignment logits that come out
of the same encoder pass. ``align`` times a known text against the clip: the
encoder runs once without decoding, and the text is aligned to its logits.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The sample rate every clip is decoded to: the model's own input rate.
RATE_HZ = 16000
#: The one dtype the package runs in.
DTYPE = "float32"


@dataclass(frozen=True)
class Loaded:
    """The processor and the model, both read from one pulled snapshot."""

    processor: Any
    model: Any


@dataclass
class Timed:
    """A clip's timed words, the text they make, and what could not be timed."""

    text: str
    words: list[dict[str, Any]] = field(default_factory=list)
    unaligned_words: list[dict[str, Any]] = field(default_factory=list)
    alignment_error: str | None = None


def read_audio(path: Path) -> Any:
    """The clip as 16 kHz mono float32 samples, decoded through the bundled FFmpeg."""
    av = importlib.import_module("av")
    np = importlib.import_module("numpy")
    parts: list[Any] = []
    with av.open(str(path)) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE_HZ)
        for frame in container.decode(stream):
            parts.extend(part.to_ndarray().reshape(-1) for part in resampler.resample(frame))
    if not parts:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(parts).astype(np.float32)


def load(model_dir: Path) -> Loaded:
    """The processor and the model from the pulled snapshot, offline, on CPU in float32."""
    transformers = importlib.import_module("transformers")
    processor = transformers.AutoProcessor.from_pretrained(str(model_dir), local_files_only=True)
    model = transformers.AutoModelForSpeechSeq2Seq.from_pretrained(
        str(model_dir), local_files_only=True, dtype=DTYPE
    )
    model.to("cpu")
    model.eval()
    return Loaded(processor=processor, model=model)


def duration_s(samples: Any) -> float:
    """The clip's length in seconds at the decode rate."""
    return len(samples) / RATE_HZ if len(samples) else 0.0


def transcribe(loaded: Loaded, samples: Any, language: str | None, mode: str) -> Timed:
    """The clip transcribed greedily with its prompt, and each word timed from the logits."""
    torch = importlib.import_module("torch")
    processor = loaded.processor
    inputs = processor.apply_transcription_request(samples, language=language, transcript_mode=mode)
    inputs = inputs.to(loaded.model.device, dtype=loaded.model.dtype)
    with torch.no_grad():
        outputs = loaded.model.generate(
            **inputs, return_alignment_logits=True, do_sample=False, num_beams=1
        )
    chunks = inputs["audio_chunk_index"]
    texts = processor.decode(outputs.sequences, skip_special_tokens=True, audio_chunk_index=chunks)
    timed = processor.align_word_timestamps(
        texts,
        outputs.alignment_logits,
        inputs["attention_mask"],
        language=language,
        audio_chunk_index=chunks,
    )
    return _timed(timed[0], texts[0])


def align(loaded: Loaded, samples: Any, text: str, language: str) -> Timed:
    """The known text timed against the clip: the encoder runs once, without decoding."""
    torch = importlib.import_module("torch")
    processor = loaded.processor
    inputs = processor(audio=[samples], return_tensors="pt")
    inputs = inputs.to(loaded.model.device, dtype=loaded.model.dtype)
    features = inputs["input_features"]
    mask = inputs["attention_mask"]
    head = loaded.model.config.alignment_head_config
    layers = [head.word_timestamp_layer + 1, head.word_boundary_layer + 1]
    with torch.no_grad():
        encoded = loaded.model.model.encoder(
            features, attention_mask=mask, output_hidden_states=layers
        )
        logits = loaded.model.get_alignment_logits(encoded, features, mask)
    timed = processor.align_word_timestamps(
        text,
        logits,
        mask,
        language=language,
        audio_chunk_index=inputs["audio_chunk_index"],
    )
    return _timed(timed, text)


def _timed(result: dict[str, Any], text: str) -> Timed:
    """The processor's dict as a ``Timed``: words as ``start_s``/``end_s``/``word``."""
    words = [
        {"start_s": float(start), "end_s": float(end), "word": str(chunk["text"])}
        for chunk in result.get("chunks", [])
        for start, end in [chunk["timestamp"]]
    ]
    error = result.get("alignment_error")
    reason = "the word could not be timed" if error is None else str(error)
    unaligned = [
        {"word": str(item["text"]), "alignment_error": reason}
        for item in result.get("unaligned_words", [])
    ]
    return Timed(
        text=text,
        words=words,
        unaligned_words=unaligned,
        alignment_error=None if error is None else str(error),
    )
