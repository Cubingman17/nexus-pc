"""NEXUS — pipeline completo en tu Windows 10.

    "oye Nexus" (o hotkey Ctrl+Alt+Espacio)  →  Whisper te entiende  →
    LLM piensa  →  tools actúan  →  voz responde

Arranque:            py -3.12 main.py            (interfaz notch + orbe)
Modo consola:        py -3.12 main.py --cli
Cerebro local:       py -3.12 main.py --ollama   (instala qwen en tu Ryzen)
Parte del mañana:    py -3.12 main.py --briefing
Probar el oído:      py -3.12 main.py --diagnostico
Menú de voces:       py -3.12 main.py --voces
"""
import queue
import sys
import threading
import time

# Consola en cp1252 (terminal sin «chcp 65001», p. ej. Git Bash o VS Code)
# rompía los print con emojis (UnicodeEncodeError) y mataba el hilo del
# pipeline ANTES de que escuchara nada → «no me detecta la voz»:
import builtins
import os
import tempfile

if sys.stdout is None:   # exe --windowed: no hay consola → log a archivo
    _log = open(os.path.join(tempfile.gettempdir(), "nexus_log.txt"),
                "a", encoding="utf-8", errors="replace")
    sys.stdout = _log
    sys.stderr = _log
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# print a prueba de balas: si el stream queda en cp1252 (consola Windows)
# o es None (exe windowed), un emoji (🛠) no debe matar el hilo — el
# UnicodeEncodeError llegaba al chat como «Tuvo un problema: 'charmap'...»
_print_real = builtins.print


def _print_seguro(*args, **kwargs):
    try:
        _print_real(*args, **kwargs)
    except Exception:
        try:
            texto = " ".join(str(a) for a in args)
            _print_real(texto.encode("utf-8", "replace").decode("utf-8"),
                        **kwargs)
        except Exception:
            pass


builtins.print = _print_seguro


def _pub(novedades, linea):
    """Manda una línea al registro de la interfaz (si está en modo GUI)."""
    if novedades is not None:
        novedades.put(linea)


def _registrar_hotkey():
    """Ctrl+Alt+Espacio despierta a NEXUS desde cualquier app (global)."""
    try:
        import config
        import keyboard
        import audio
        tecla = getattr(config, "HOTKEY", "ctrl+alt+space")
        keyboard.add_hotkey(tecla, audio.forzar, suppress=False)
        print(f"⌨️  Hotkey global listo: {tecla} me despierta.")
    except Exception as exc:
        print(f"[hotkey no disponible: {type(exc).__name__}: {exc}] "
              "(instala con:  py -3.12 -m pip install keyboard)")


def pipeline(novedades=None):
    """El bucle del mayordomo. Corre en su propio hilo cuando hay interfaz."""
    import audio
    import estado
    import llm
    import stt
    import tts

    import config
    mostrar_transcripcion = getattr(config, "SHOW_TRANSCRIPT", False)

    history = []
    try:
        llm._client()      # valida proveedor y API key temprano (mensaje claro si falta)
        stt._get_model()   # precarga Whisper para que la primera orden no tarde
        llm.precargar()    # modelo LOCAL caliente: la 1ª orden no espera la carga
        cerebro = llm._proveedor_activo()
        print(f"🧠  Cerebro: {cerebro} · modelo {llm.model_name()}"
              + ("  (auto: nube si hay internet, local si no)" if
                 getattr(config, 'PROVIDER', '') == 'auto' else ""))
    except SystemExit as exc:
        print(exc)
        _pub(novedades, str(exc).strip())
        estado.set_texto("jarvis", "Revisa la consola: falta la API key.")
        return

    _registrar_hotkey()
    estado.set_modo("esperando")
    estado.set_texto("jarvis", "Todos los sistemas en línea, señor.")
    _pub(novedades, "✦ Nexus: Todos los sistemas en línea. Di «oye Nexus» o Ctrl+Alt+Espacio.")
    tts.speak("Todos los sistemas en línea. Di oye Nexus cuando me necesites.")

    while True:
        # el oído es a prueba de balas, pero si AUN ASÍ se cae,
        # el hilo no muere: reporta, espera y vuelve a intentarlo
        try:
            audio.wait_for_wake()
        except Exception as exc:
            print(f"❌  El oído se cayó ({type(exc).__name__}: {exc}); lo levanto en 2 s.")
            time.sleep(2)
            continue
        try:
            tts.chime()
            time.sleep(0.18)  # para no grabar la cola del wake word

            estado.set_modo("escuchando")
            grabado = audio.record_command()
        except Exception as exc:
            print(f"❌  Grabando la orden falló ({type(exc).__name__}: {exc}); sigo vivo.")
            estado.set_modo("esperando")
            continue
        if grabado is None:
            tts.speak("No oí nada, señor.")
            continue

        try:
            # Whisper ya transcribió MIENTRAS grababas: si cubre todo,
            # el texto está listo al instante (cero espera extra)
            texto = audio.texto_vivo(grabado)
            if texto is None:
                texto = stt.transcribe(grabado)
        except Exception as exc:
            print(f"❌  Error en Whisper: {exc}")
            tts.speak("Tuve un problema con el oído, señor. Revisa la consola.")
            continue

        print(f"🗣  Tú: {texto}")
        try:
            import panel          # la orden queda en el chat del panel
            panel.chat("tu", texto)
        except Exception:
            pass
        if mostrar_transcripcion:
            estado.set_texto("tu", texto or "…")
            _pub(novedades, f"🗣 Tú: {texto or '(silencio)'}")
        else:
            # sin transcripción en pantalla: solo un pulso de "te oí"
            estado.set_texto("tu", "")
        if not texto:
            tts.speak("No te entendí, señor. ¿Me lo repites?")
            continue

        estado.set_modo("pensando")
        try:
            respuesta, history = llm.respond(texto, history)
        except Exception as exc:
            print(f"❌  Error del cerebro: {exc}")
            estado.set_emocion("triste", 4.0)
            tts.speak("Tuve un problema con mi cerebro, señor. Revisa la consola.",
                      emocion="triste")
            continue

        emocion, respuesta = llm.extraer_emocion(respuesta)
        if emocion and emocion != "neutral":
            estado.set_emocion(emocion)
        print(f"✦  Nexus: {respuesta}")
        limpio = tts.plano(respuesta)          # sin marcas <en> en la pantalla
        estado.set_texto("jarvis", limpio)
        _pub(novedades, f"✦ Nexus: {limpio}")
        try:
            import panel          # la respuesta también vive en el chat
            panel.chat("nexus", limpio)
        except Exception:
            pass
        tts.speak(respuesta, emocion=emocion)  # la voz sí usa las marcas
        estado.set_modo("esperando")


def main():
    if "--ollama" in sys.argv:
        import llm
        llm.ollama_asistente()  # revisa/instala el cerebro local
        return
    if "--briefing" in sys.argv:
        import briefing
        briefing.briefing()  # resume el día y sale
        return
    if "--version" in sys.argv:
        import version
        print(f"{version.APP_NAME} v{version.APP_VERSION}")
        return
    if "--test-music" in sys.argv:
        import json
        import tools
        print(json.dumps(tools.music_info(), ensure_ascii=False))
        print(tools.music_control("toggle"))
        return
    if "--test-smtc" in sys.argv:
        import json
        import time
        import tools
        t0 = time.time()
        print("importando winsdk...", flush=True)
        try:
            mgr = tools._smtc_manager()
            print(f"manager OK en {time.time()-t0:.1f}s", flush=True)
            print("sesiones:", json.dumps(tools.list_music_sessions(),
                                          ensure_ascii=False), flush=True)
        except Exception as exc:
            print(f"FALLO tras {time.time()-t0:.1f}s: {type(exc).__name__}: {exc}",
                  flush=True)
        print("info:", json.dumps(tools.music_info(), ensure_ascii=False),
              flush=True)
        return
    if "--test-chats" in sys.argv:
        # prueba de las sesiones de chat dentro del exe (paths a temp)
        import json as _json
        from pathlib import Path as _P
        import tempfile as _tf
        import webui
        _tmp = _P(_tf.gettempdir()) / "nexus_chats_test.json"
        _viejo = _P(_tf.gettempdir()) / "nexus_chat_test_legacy.json"
        webui.CHATS_PATH = _tmp
        webui.CHAT_PATH = _viejo
        _viejo.write_text(_json.dumps([
            {"quien": "tu", "texto": "hola nexus de antes"},
            {"quien": "nexus", "texto": "hola, señor"}]), encoding="utf-8")
        webui._chats_cargar()
        api = webui.Api.__new__(webui.Api)
        print("listar (migrado):",
              _json.dumps(api.chats("listar"), ensure_ascii=False), flush=True)
        sid = api.chats("nueva")
        print("nueva:", sid, "actual:", api.chats("actual"), flush=True)
        webui._chat_agregar("tu", "qué hora es")
        webui._chat_agregar("nexus", "son las once")
        print("historial nueva:",
              _json.dumps(api.chats("historial", sid), ensure_ascii=False),
              flush=True)
        tit = [s["titulo"] for s in api.chats("listar") if s["id"] == sid]
        print("titulo auto:", tit, flush=True)
        print("renombrar:", api.chats("renombrar", sid, "hora de prueba"),
              flush=True)
        vieja = [s["id"] for s in api.chats("listar")
                 if s["titulo"] == "hola nexus de antes"]
        api.chats("abrir", vieja[0])
        print("historial sesion migrada:",
              _json.dumps(api.chats("historial"), ensure_ascii=False)[:100],
              flush=True)
        print("borrar nueva:", api.chats("borrar", sid), flush=True)
        print("listar final:",
              _json.dumps(api.chats("listar"), ensure_ascii=False), flush=True)
        print("chat_borrar (sesion actual):", api.chat_borrar(), flush=True)
        webui._chats_guardar_ahora()
        print("persiste en disco:", _tmp.read_text(encoding="utf-8")[:140],
              flush=True)
        _tmp.unlink(missing_ok=True)
        _viejo.unlink(missing_ok=True)
        print("CHATS_TEST_OK", flush=True)
        return
    if "--diagnostico" in sys.argv or "--test-mic" in sys.argv:
        import diagnostico
        diagnostico.main()  # prueba de micrófono: ¿me oyes?, ¿qué score logro?
        return
    if "--test-stt" in sys.argv:
        # prueba del oído completa dentro del exe: graba 4 s y transcribe
        import numpy as np
        import sounddevice as sd
        import config
        import stt
        print("Grabando 4 s... habla ahora")
        a = sd.rec(int(config.SAMPLE_RATE * 4), samplerate=config.SAMPLE_RATE,
                   channels=1, dtype="int16")
        sd.wait()
        rms = float(np.sqrt(np.mean(a.astype(np.float32) ** 2)))
        print(f"RMS grabado: {rms:.0f}")
        print("Transcribiendo con Whisper...")
        print("STT:", stt.transcribe(a.reshape(-1)))
        return
    if "--voces" in sys.argv:
        import tts
        tts.demo_voces()    # menú de voces: escucha y elige la tuya
        return
    if "--cli" in sys.argv:
        pipeline()  # modo consola clásico, sin interfaz
        return

    # Modo estrella: interfaz web (HTML/SVG, nitidez de verdad) con
    # el pipeline en su propio hilo; si pywebview falla → tkinter
    import estado

    novedades = queue.Queue()
    hilo = threading.Thread(target=pipeline, args=(novedades,), daemon=True)
    hilo.start()
    estado.set_modo("arrancando")
    try:
        import webui
        webui.arrancar(novedades)
    except Exception as exc:
        print(f"[interfaz web no disponible: {type(exc).__name__}: {exc}] "
              "→ uso la interfaz tkinter")
        import gui
        gui.arrancar(novedades)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n👋 Apagando sistemas. Hasta luego, señor.")
