"""Transcrição local, opcional, apenas dos trechos candidatos.

Usa faster-whisper na CPU. Ative com PAJAU_TRANSCRIBE=true no .env.
A transcrição é o que permite à IA entender o que foi dito ("consegui!", "morri de novo"),
então melhora bastante as escolhas. Nada de áudio é enviado para a API.
"""
from __future__ import annotations

import os
import wave
from pathlib import Path

import numpy as np

from ..ai.config import env_flag



def transcription_enabled() -> bool:
    return env_flag("PAJAU_TRANSCRIBE", False)


_MODELS: dict[str, object] = {}
# A legenda é pouca fala (um Short) e aparece na tela: vale o modelo maior, que erra bem menos com música e golpes por trás.
SUBTITLE_MODEL = "large-v3-turbo"


def _load_model(size: str | None = None):
    size = size or os.getenv("PAJAU_WHISPER_MODEL", "small").strip() or "small"
    if size not in _MODELS:
        try:
            from faster_whisper import WhisperModel
        except ImportError as error:
            raise RuntimeError(
                "PAJAU_TRANSCRIBE=true exige o pacote faster-whisper: pip install faster-whisper"
            ) from error
        _MODELS[size] = WhisperModel(size, device="cpu", compute_type="int8")
    return _MODELS[size]


def _sure(segment) -> bool:
    """Frase que o Whisper ouviu com segurança. As inventadas sobre música e golpes ("Tchau!", "Os Os Os", "Dos ovos")
    vêm com palavras de baixa confiança."""
    words = segment.words or []
    if not words or segment.avg_logprob < -1.0:
        return False
    return sum(w.probability for w in words) / len(words) >= 0.55


def _read_window(wav_path: Path, start: float, end: float) -> np.ndarray:
    with wave.open(str(wav_path), "rb") as audio:
        rate = audio.getframerate()
        audio.setpos(min(audio.getnframes(), int(start * rate)))
        frames = audio.readframes(max(0, int((end - start) * rate)))
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


# Frases que o Whisper "inventa" em trechos de música ou silêncio.
HALLUCINATIONS = (
    "amara.org", "legendas pela comunidade", "legenda adriana", "obrigado por assistir",
    "inscreva-se", "se inscreva", "ative o sininho", "transcrição e legendas",
)


def _is_hallucination(text: str) -> bool:
    lowered = text.lower()
    return any(phrase in lowered for phrase in HALLUCINATIONS)


def transcribe_windows(
    wav_path: str | Path,
    windows: list[tuple[float, float]],
    language: str | None = None,
    max_chars: int = 700,
    with_times: bool = False,
    spans: list | None = None,
) -> list[str]:
    """Transcreve cada janela (início, fim) do WAV mono 16 kHz gerado pela análise.

    with_times=True devolve linhas "[t=5020] fala", com o segundo na live, para cortes precisos.
    spans: se dado, recebe (início, fim) de cada frase na live, para o corte não cair no meio de uma.
    """
    model = _load_model()
    language = language or os.getenv("PAJAU_WHISPER_LANGUAGE", "pt").strip() or None
    texts: list[str] = []
    for start, end in windows:
        samples = _read_window(Path(wav_path), start, end)
        if samples.size == 0:
            texts.append("")
            continue
        segments, _ = model.transcribe(samples, language=language, vad_filter=True, beam_size=1,
                                       word_timestamps=spans is not None)  # o segmento inclui o silêncio em volta
        pieces = []
        for segment in segments:
            spoken = segment.text.strip()
            if not spoken or _is_hallucination(spoken):
                continue
            pieces.append(f"[t={start + segment.start:.0f}] {spoken}" if with_times else spoken)
            if spans is not None:
                words = segment.words or []
                low, high = (words[0].start, words[-1].end) if words else (segment.start, segment.end)
                spans.append((round(float(start + low), 2), round(float(start + high), 2)))
        texts.append(("\n" if with_times else " ").join(pieces)[:max_chars])
    return texts


def transcribe_words(video: str | Path, start: float, end: float) -> list[tuple[float, float, str]]:
    """Palavras faladas num trecho do vídeo, com tempo relativo ao início do trecho. Para a legenda."""
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(video),
                          "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if samples.size == 0:
        return []
    language = os.getenv("PAJAU_WHISPER_LANGUAGE", "pt").strip() or None
    model = _load_model(os.getenv("PAJAU_LEGENDA_MODELO", SUBTITLE_MODEL).strip() or SUBTITLE_MODEL)
    segments, _ = model.transcribe(samples, language=language, vad_filter=True, beam_size=5, word_timestamps=True,
                                   condition_on_previous_text=False,  # sem isso, um erro puxa o outro ("Os Os Os")
                                   temperature=0.0)  # sem chute: na dúvida o Whisper sorteia frases ("A cidade no Brasil")
    words = []
    for segment in segments:
        if _is_hallucination(segment.text) or not _sure(segment):
            continue
        for word in segment.words or []:
            text = word.word.strip()
            if text.startswith("-") and words:  # "Vinga" + "-se" é uma palavra só
                words[-1] = (words[-1][0], float(word.end), words[-1][2] + text)
            elif text:
                words.append((float(word.start), float(word.end), text))
    return words
