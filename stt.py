"""Oído: Whisper corriendo 100% local con faster-whisper (sin internet)."""
import builtins as _builtins
import os

import numpy as np

import config

# En el .exe el hook de PyInstaller de huggingface_hub apunta HF_HOME/HF_HUB_CACHE
# al bundle temporal (_MEI...) y ahí no hay modelos. Forzamos la caché real del
# usuario ANTES de que nada importe huggingface_hub para que cualquier llamada
# posterior (p.ej. la descarga del VAD) use la ruta correcta.
_HF_HOME = os.path.join(os.path.expanduser("~"), ".cache", "huggingface")
os.environ["HF_HOME"] = _HF_HOME
os.environ["HF_HUB_CACHE"] = os.path.join(_HF_HOME, "hub")

# print a prueba de balas local (por si este módulo se importa sin main.py):
# en consola cp1252 un emoji no debe matar el hilo del oído
_pr = _builtins.print


def _ps(*a, **k):
    try:
        _pr(*a, **k)
    except Exception:
        try:
            _pr(" ".join(str(x) for x in a).encode("utf-8", "replace")
                .decode("utf-8"), **k)
        except Exception:
            pass


_builtins.print = _ps

_model = None


def ruta_modelo(nombre):
    """Ruta LOCAL del modelo faster-whisper en la caché HuggingFace del
    usuario. En el .exe el hook de PyInstaller de huggingface_hub apunta
    HF_HUB_CACHE al bundle (_MEI...) y ahí NO están los modelos →
    ONNXRuntimeError NO_SUCHFILE → «problema con el oído». Pasando la
    ruta local explícita, faster-whisper carga el modelo del usuario sin
    internet y sin depender del bundle."""
    candidatos = []
    home = os.path.expanduser("~")
    candidatos.append(os.path.join(home, ".cache", "huggingface", "hub"))
    env_home = os.environ.get("HF_HOME")
    if env_home:
        candidatos.append(os.path.join(env_home, "hub"))
    env_cache = os.environ.get("HF_HUB_CACHE")
    if env_cache:
        candidatos.append(env_cache)
    for base in candidatos:
        d = os.path.join(base, f"models--Systran--faster-whisper-{nombre}")
        if os.path.isdir(d):
            snaps = os.path.join(d, "snapshots")
            if os.path.isdir(snaps) and os.listdir(snaps):
                return os.path.join(snaps, sorted(os.listdir(snaps))[-1])
            return d
    return nombre   # no está en caché: que intente descargarlo (modo dev con internet)


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        ruta = ruta_modelo(config.WHISPER_MODEL)
        print(f"⏳ Cargando Whisper '{config.WHISPER_MODEL}' desde {ruta}...")
        _model = WhisperModel(
            ruta,
            device=config.WHISPER_DEVICE,
            compute_type="int8",
        )
    return _model


def transcribe(audio_int16):
    """audio_int16: numpy 1-D. Devuelve el texto en español.

    beam_size=1 y sin condicionar al texto previo: en CPU es ~3 veces
    más rápido y para órdenes cortas el español sale igual de bueno."""
    if audio_int16 is None or len(audio_int16) < 1600:
        return ""               # <0.1 s: el encoder ONNX revienta con 0 muestras
    model = _get_model()
    audio_f32 = audio_int16.astype(np.float32) / 32768.0
    # vad_filter=False: el VAD silero se carga desde la caché HF y en el .exe
    # eso daba NO_SUCHFILE (_MEI...); el corte por silencio ya lo hace
    # record_command antes de llamar aquí.
    segments, _info = model.transcribe(
        audio_f32, language=config.LANGUAGE, vad_filter=False,
        beam_size=1, condition_on_previous_text=False,
    )
    return " ".join(s.text.strip() for s in segments).strip()
