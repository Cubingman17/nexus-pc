"""Estado compartido entre el oído, el cerebro, la voz y la interfaz.

Los hilos escriben aquí y la interfaz (gui.py) lee cada 100 ms para
mover la esfera y actualizar los subtítulos.
"""
import threading
import time

_lock = threading.Lock()
_estado = {
    "modo": "arrancando",  # arrancando | esperando | escuchando | pensando | hablando
    "tu": "",              # última frase reconocida
    "jarvis": "",          # última respuesta
    "aviso": "",           # burbuja de notificación: la GUI la muestra ~3 s
    "crono": "",           # cuenta atrás visible en la pastilla ("24:59" o "")
    "emocion": "",         # emoción vigente de NEXUS (la mascota reacciona)
    "_emocion_t": 0.0,     # cuándo expira la emoción (TTL)
}

EMOCIONES = ("neutral", "feliz", "emocionado", "triste", "enojado",
             "sorprendido", "gracioso", "pensativo", "celebrar", "dormido")


def set_modo(modo):
    with _lock:
        _estado["modo"] = modo


def set_texto(quien, texto):  # quien: "tu" | "jarvis"
    with _lock:
        _estado[quien] = texto


def set_aviso(texto):
    """Notificación para la isla: «✓ Anotado», «⏰ Recordatorio»…"""
    with _lock:
        _estado["aviso"] = texto


def set_crono(texto):
    """Cuenta atrás del enfoque: 'MM:SS' o '' para apagarla."""
    with _lock:
        _estado["crono"] = texto


def set_emocion(emocion, segundos=7.0):
    """NEXUS muestra una emoción (la mascota reacciona en el notch y el
    panel). Expira sola a los `segundos` para no quedar pegada."""
    with _lock:
        e = str(emocion or "").strip().lower()
        if e not in EMOCIONES:
            e = "neutral"
        _estado["emocion"] = e
        _estado["_emocion_t"] = (time.time() + segundos) if e != "neutral" else 0.0


def get():
    with _lock:
        d = dict(_estado)
    if d.get("_emocion_t") and time.time() > d["_emocion_t"]:
        d["emocion"] = ""
        d["_emocion_t"] = 0.0
    d.pop("_emocion_t", None)
    return d
