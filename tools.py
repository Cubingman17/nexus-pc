"""Las manos de NEXUS: herramientas reales sobre tu PC con Windows 10."""
import datetime
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

import psutil

import estado

try:
    import winsound  # solo existe en Windows

    _WINDOWS = True
except ImportError:
    _WINDOWS = False

try:
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    _PYCAW = True
except Exception:
    _PYCAW = False


NOTES_FILE = Path.home() / "jarvis_notas.txt"

APP_ALIASES = {
    "chrome": "chrome", "navegador": "chrome",
    "edge": "msedge",
    "vscode": "code", "vs code": "code", "editor": "code", "visual studio code": "code",
    "spotify": "spotify", "discord": "discord", "whatsapp": "whatsapp",
    "calculadora": "calc", "bloc de notas": "notepad", "notas": "notepad",
    "explorador": "explorer", "explorador de archivos": "explorer",
    "paint": "mspaint",
    "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
    "configuracion": "ms-settings:",
    "minecraft": "minecraft:",   # Minecraft Bedrock (tienda de Microsoft)
    "arduino": "arduino ide", "arduino ide": "arduino ide",
    "dopamine": "dopamine",
    "música": "dopamine", "musica": "dopamine", "music": "dopamine",
    "reproductor": "dopamine", "reproductor de música": "dopamine",
}

# Rutas de instalación típicas para apps que no están ni en PATH ni App Paths
APP_PATHS = {
    "arduino ide": [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Arduino IDE\Arduino IDE.exe"),
        r"C:\Program Files\Arduino IDE\Arduino IDE.exe",
    ],
    "dopamine": [
        r"C:\Program Files (x86)\Dopamine\Dopamine.exe",
        r"C:\Program Files\Dopamine\Dopamine.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Dopamine\Dopamine.exe"),
    ],
}


def _find_app(exe):
    """¿La app existe de verdad? PATH → registro App Paths → rutas conocidas.

    Devuelve lo que hay que pasarle a `start`, o None si no está instalada.
    """
    if exe.endswith(":"):  # URIs de shell: ms-settings:, minecraft:
        return exe
    if shutil.which(exe):  # chrome, notepad, mspaint... están en PATH
        return exe
    try:  # App Paths del registro: así 'start' resuelve code, spotify, winword...
        import winreg
        for raiz in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(
                    raiz, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
                ) as clave:
                    ruta, _ = winreg.QueryValueEx(
                        clave, exe if exe.endswith(".exe") else exe + ".exe"
                    )
                    if ruta:
                        return ruta
            except OSError:
                continue
    except Exception:
        pass
    for ruta in APP_PATHS.get(exe, []):
        if os.path.isfile(ruta):
            return ruta
    return None

FOLDER_ALIASES = {
    "escritorio": Path.home() / "Desktop",
    "descargas": Path.home() / "Downloads",
    "documentos": Path.home() / "Documents",
    "imagenes": Path.home() / "Pictures", "imágenes": Path.home() / "Pictures",
    "videos": Path.home() / "Videos", "vídeos": Path.home() / "Videos",
    "musica": Path.home() / "Music", "música": Path.home() / "Music",
    "canciones": Path.home() / "Music" / "canciones",
}

# Extensiones que Jarvis considera canciones
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".flac", ".ogg", ".wma", ".aac")


def _desktop_path():
    """Soporta escritorio normal y de OneDrive."""
    for candidate in (Path.home() / "Desktop", Path.home() / "OneDrive" / "Desktop"):
        if candidate.exists():
            return candidate
    return Path.home() / "Desktop"


# ═══════════════════════ Implementaciones ═══════════════════════


def get_time():
    return datetime.datetime.now().strftime("Son las %I:%M %p.").lstrip("0")


def get_date():
    dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
             "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    hoy = datetime.date.today()
    return f"Hoy es {dias[hoy.weekday()]} {hoy.day} de {meses[hoy.month - 1]} de {hoy.year}."


CLIMA_CACHE = Path.home() / "nexus_clima.json"


def get_weather():
    """Clima actual con caché de 10 min (wttr.in, sin API key).
    Devuelve un texto corto para leer en voz alta."""
    ahora = time.time()
    try:
        datos = _leer_json(CLIMA_CACHE, {})
        if datos.get("ts", 0) > ahora - 600 and datos.get("texto"):
            return datos["texto"]
    except Exception:
        pass
    try:
        import urllib.request
        import config
        ciudad = getattr(config, "CITY", "") or ""
        url = f"https://wttr.in/{ciudad}?format=j1" if ciudad \
            else "https://wttr.in/?format=j1"
        req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=5) as r:
            j = json.loads(r.read().decode("utf-8"))
        c = j["current_condition"][0]
        lugar = j.get("nearest_area", [{}])[0].get("areaName", [{}])[0] \
            .get("value", "")
        desc = c["weatherDesc"][0]["value"]
        temp = c["temp_C"]
        sens = c["FeelsLikeC"]
        hum = c["humidity"]
        viento = c["windKmph"]
        texto = (f"En {lugar or 'tu zona'} hay {temp} grados, {desc.lower()}, "
                 f"sensación de {sens} grados, humedad {hum} por ciento y "
                 f"viento de {viento} kilómetros por hora.")
        _guardar_json(CLIMA_CACHE, {"ts": ahora, "texto": texto})
        return texto
    except Exception:
        return "No pude consultar el clima ahora (sin internet o wttr.in caído)."


_ICONOS_CLIMA = [
    ("despejado", "☀️"), ("soleado", "☀️"), ("clear", "☀️"),
    ("parcial", "⛅"), ("nublado", "☁️"), ("nube", "☁️"), ("overcast", "☁️"),
    ("niebla", "🌫️"), ("neblina", "🌫️"), ("niebla", "🌫️"),
    ("lluvia", "🌧️"), ("drizzle", "🌦️"), ("chubasco", "🌧️"), ("aguacero", "🌧️"),
    ("nieve", "🌨️"), ("granizo", "🌨️"), ("tormenta", "⛈️"), ("trueno", "⛈️")]


def _icono_clima(desc):
    d = (desc or "").lower()
    for k, ic in _ICONOS_CLIMA:
        if k in d:
            return ic
    return "🌤️"


def weather_data():
    """Clima actual como dict (para la tarjeta de Inicio del panel).
    Mismo caché de 10 min que get_weather."""
    ahora = time.time()
    try:
        datos = _leer_json(CLIMA_CACHE, {})
        if datos.get("ts", 0) > ahora - 600 and datos.get("data"):
            return datos["data"]
    except Exception:
        pass
    try:
        import urllib.request
        import config
        ciudad = getattr(config, "CITY", "") or ""
        url = f"https://wttr.in/{ciudad}?format=j1" if ciudad \
            else "https://wttr.in/?format=j1"
        req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=5) as r:
            j = json.loads(r.read().decode("utf-8"))
        c = j["current_condition"][0]
        lugar = j.get("nearest_area", [{}])[0].get("areaName", [{}])[0] \
            .get("value", "")
        desc = c["weatherDesc"][0]["value"]
        data = {"lugar": lugar or "Tu zona", "temp": c["temp_C"],
                "desc": desc, "icono": _icono_clima(desc),
                "sens": c["FeelsLikeC"], "hum": c["humidity"],
                "viento": c["windKmph"]}
        # refresca también el texto cacheado de get_weather
        texto = (f"En {data['lugar']} hay {data['temp']} grados, "
                 f"{data['desc'].lower()}, sensación de {data['sens']} grados, "
                 f"humedad {data['hum']} por ciento y viento de "
                 f"{data['viento']} kilómetros por hora.")
        _guardar_json(CLIMA_CACHE, {"ts": ahora, "texto": texto, "data": data})
        return data
    except Exception:
        return {"lugar": "", "temp": "", "desc": "Sin datos de clima",
                "icono": "🌫️", "sens": "", "hum": "", "viento": "",
                "error": "sin internet o wttr.in caído"}


# ══════════ MÚSICA: SMTC (Dopamine, Spotify, Chrome, lo que sea) ══════

PORTADA_PATH = Path(tempfile.gettempdir()) / "nexus_portada.jpg"


def _run_aw(op, timeout=10.0):
    """Ejecuta una IAsyncOperation de WinRT (winsdk) con asyncio:
    hay que await-earla dentro de una coroutine, asyncio.run(op) solo
    acepta coroutines nativas.

    Va en un hilo worker con timeout: dentro del .exe congelado (sin
    message loop) request_async() puede quedarse colgado para siempre y
    eso congelaría la llamada de la UI; aquí peor caso devuelve TimeoutError
    tras `timeout` segundos y el llamador responde con un error limpio."""
    import asyncio
    import queue as _q
    import threading as _th
    async def _w():
        return await op
    q = _q.Queue()
    def _job():
        try:
            q.put((True, asyncio.run(_w())))
        except BaseException as e:
            q.put((False, e))
    # hilo DAEMON: si la operación WinRT se queda colgada para siempre,
    # el proceso aun puede terminar (un hilo no-daemon bloquearía el exit)
    _th.Thread(target=_job, daemon=True).start()
    ok, val = q.get(timeout=timeout)
    if not ok:
        raise val
    return val


def _smtc_manager():
    """El gestor global de sesiones de media de Windows (SMTC)."""
    from winsdk.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as M)
    return _run_aw(M.request_async(), timeout=8.0)


def _leer_portada(ref):
    """La portada (thumbnail) de la sesión, guardada en disco para la UI."""
    if ref is None:
        return ""
    try:
        import asyncio
        from winsdk.windows.storage.streams import DataReader
        stream = _run_aw(ref.open_read_async(), timeout=3.0)
        rd = DataReader(stream)
        data = b""
        while True:
            n = _run_aw(rd.load_async(65536), timeout=3.0)
            if not n:
                break
            data += bytes(rd.read_bytes(n))
        if data[:3] == b"\xff\xd8\xff" or data[:4] == b"RIFF" or data[:4] == b"\x89PNG":
            PORTADA_PATH.write_bytes(data)
            return str(PORTADA_PATH)
        # a veces llega como BMP u otro: igual la guardamos
        if len(data) > 200:
            PORTADA_PATH.write_bytes(data)
            return str(PORTADA_PATH)
    except Exception:
        pass
    return ""


def _sesion_actual(mgr):
    """La sesión de verdad: get_current_session() a veces devuelve una
    sesión fantasma (p. ej. una pestaña de Chrome en pausa) aunque otra
    app (Dopamine, Spotify) esté reproduciendo. Recorremos TODAS las
    sesiones y elegimos la que esté playing/paused, prefiriendo la que
    tenga título."""
    try:
        sesiones = list(mgr.get_sessions())
    except Exception:
        sesiones = []
    candidatas = []
    for s in sesiones:
        try:
            st = int(s.get_playback_info().playback_status)
        except Exception:
            continue
        if st not in (4, 5):      # 4=playing, 5=paused
            continue
        titulo = ""
        try:
            props = _run_aw(s.try_get_media_properties_async())
            titulo = props.title or ""
        except Exception:
            pass
        try:
            app = s.source_app_user_model_id or ""
        except Exception:
            app = ""
        candidatas.append((st == 4, bool(titulo), app, s))
    if candidatas:
        # 1º la que está sonando, 2º la que tiene título, 3º por app
        candidatas.sort(key=lambda c: (not c[0], not c[1]))
        return candidatas[0][3]
    try:
        return mgr.get_current_session()
    except Exception:
        return None


def music_info():
    """Lo que suena AHORA en cualquier app con SMTC (Dopamine, Spotify…):
    título, artista, álbum, portada, estado y progreso. Para la UI y para
    que NEXUS hable de la música."""
    try:
        # Dopamine no expone SMTC: si su medidor de audio dice que está
        # SONANDO de verdad, es la fuente (rápida, por SQLite); así la
        # pestaña no se queda pegada a otra sesión SMTC vieja
        hwnd, tw = _dopamine_ventana()
        if hwnd and " - " in (tw or ""):
            pico = _dopamine_pico()
            if pico is not None and pico > 0.005:
                return _con_color(_info_dopamine())
        mgr = _smtc_manager()
        s = _sesion_actual(mgr)
        if s is None:
            # sin SMTC: Dopamine se lee por su VENTANA (no expone SMTC)
            return _con_color(_info_dopamine())
        props = _run_aw(s.try_get_media_properties_async())
        estados = {0: "closed", 1: "opened", 2: "changing", 3: "stopped",
                   4: "playing", 5: "paused"}
        est = estados.get(int(s.get_playback_info().playback_status), "stopped")
        pos = dur = 0
        try:
            tl = s.get_timeline_properties()
            pos = tl.position.total_seconds()
            dur = tl.end_time.total_seconds()
        except Exception:
            pass
        app = ""
        try:
            app = s.source_app_user_model_id
        except Exception:
            pass
        return _con_color({"sonando": est in ("playing", "paused", "changing"),
                "titulo": props.title or "", "artista": props.artist or "",
                "album": props.album_title or "", "estado": est,
                "pos": round(pos, 1), "dur": round(dur, 1),
                "portada": _leer_portada(props.thumbnail), "app": app or ""})
    except Exception as exc:
        return _con_color({"sonando": False, "error": f"{type(exc).__name__}: {exc}",
                "titulo": "", "artista": "", "album": "", "estado": "stopped",
                "pos": 0, "dur": 0, "portada": "", "app": ""})


# ── color dominante de una portada (como Dopamine con su etiqueta) ──
_COLOR_CACHE = {}


def _color_dominante(ruta):
    """El color más VIVO de una portada (saturado y no-negro), en
    '#rrggbb'. Sirve para teñir la página de Música con los colores de
    la canción, igual que hace Dopamine con el nombre del artista."""
    if not ruta:
        return ""
    if ruta in _COLOR_CACHE:
        return _COLOR_CACHE[ruta]
    color = ""
    try:
        from PIL import Image
        img = Image.open(ruta).convert("RGB")
        img.thumbnail((48, 48))
        q = img.quantize(colors=6)
        pal = q.getpalette()
        cont = q.getcolors() or []
        mejor = None
        for n, idx in cont:
            r, g, b = pal[idx * 3: idx * 3 + 3]
            mx, mn = max(r, g, b), min(r, g, b)
            if mx < 40:                      # casi negro → descartar
                continue
            puntos = n * (mx - mn + 1) * (mx + 1)   # premia vivo+brillante
            if mejor is None or puntos > mejor[0]:
                mejor = (puntos, (r, g, b))
        if mejor is None and cont:
            n, idx = max(cont)
            r, g, b = pal[idx * 3: idx * 3 + 3]
            mejor = (0, (r, g, b))
        if mejor:
            color = "#{:02x}{:02x}{:02x}".format(*mejor[1])
    except Exception:
        color = ""
    _COLOR_CACHE[ruta] = color
    if len(_COLOR_CACHE) > 30:
        _COLOR_CACHE.pop(next(iter(_COLOR_CACHE)))
    return color


def _con_color(info):
    """Añade a un dict de music_info el color dominante de su portada."""
    if isinstance(info, dict):
        info["color"] = _color_dominante(info.get("portada") or "")
    return info


def music_control(accion):
    """Controla lo que suena (SMTC): play, pause, toggle, next, prev, stop."""
    a = (accion or "").lower()
    try:
        mgr = _smtc_manager()
        s = _sesion_actual(mgr)
        if s is None:
            # sin SMTC: si Dopamine está abierto se controla con las
            # TECLAS MULTIMEDIA (él mismo las coge)
            if _dopamine_ventana()[0] or (_dopamine_pico() or 0) > 0:
                teclas = {"play": 0xB3, "pause": 0xB3, "toggle": 0xB3,
                          "play_pause": 0xB3, "reproducir": 0xB3,
                          "reanudar": 0xB3, "pausar": 0xB3, "cambia": 0xB3,
                          "next": 0xB0, "siguiente": 0xB0, "salta": 0xB0,
                          "salto": 0xB0, "prev": 0xB1, "previous": 0xB1,
                          "anterior": 0xB1, "vuelve": 0xB1,
                          "stop": 0xB2, "parar": 0xB2}
                vk = teclas.get(a)
                if vk is not None:
                    _tecla_media(vk)
                    time.sleep(0.5)
                    return music_info()
            return "No hay nada sonando ahora, señor."
        import asyncio
        if a in ("play", "reproducir", "reanudar"):
            _run_aw(s.try_play_async())
        elif a in ("pause", "pausar"):
            _run_aw(s.try_pause_async())
        elif a in ("toggle", "play_pause", "cambia", "play/pause"):
            _run_aw(s.try_toggle_play_pause_async())
        elif a in ("next", "siguiente", "salta", "salto"):
            _run_aw(s.try_skip_next_async())
        elif a in ("prev", "previous", "anterior", "vuelve"):
            _run_aw(s.try_skip_previous_async())
        elif a in ("stop", "parar", "stop"):
            _run_aw(s.try_stop_async())
        else:
            return f"Acción de música desconocida: {accion}"
        time.sleep(0.4)
        return music_info()
    except Exception as exc:
        return f"No pude controlar la música: {type(exc).__name__}: {exc}"


def list_music_sessions():
    """Diagnóstico: todas las sesiones SMTC que ve Windows ahora mismo
    (app, título, estado). Sirve para comprobar que Dopamine/Spotify/
    Chrome exponen su música («qué apps de música ves sonando»)."""
    estados = {0: "closed", 1: "opened", 2: "changing", 3: "stopped",
               4: "playing", 5: "paused"}
    try:
        mgr = _smtc_manager()
        out = []
        for s in mgr.get_sessions():
            try:
                st = estados.get(int(s.get_playback_info().playback_status),
                                 "?")
            except Exception:
                st = "?"
            app = ""
            try:
                app = s.source_app_user_model_id or ""
            except Exception:
                pass
            titulo = ""
            try:
                props = _run_aw(s.try_get_media_properties_async())
                titulo = props.title or ""
            except Exception:
                pass
            out.append({"app": app, "titulo": titulo, "estado": st})
        return out
    except Exception as exc:
        return f"error: {type(exc).__name__}: {exc}"


def _tecla_media(vk):
    """Presiona una tecla multimedia (play/pause, next, prev)."""
    import ctypes
    u = ctypes.windll.user32
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)      # KEYEVENTF_KEYUP


def _dopamine_ventana():
    """(hwnd, título) de la ventana PRINCIPAL de Dopamine, visible o no
    (cuando está en la bandeja sigue existiendo). Dopamine NO expone
    SMTC: el título de su ventana es «Artista - Canción». Tiene ventanas
    auxiliares (CiceroUIWndFrame, IME) que hay que descartar."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    candidatas = []          # (puntos, hwnd, título)
    BASURA = {"cicerouiwndframe", "default ime", "msctfime ui"}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        buf = ctypes.create_unicode_buffer(256)
        if u.GetWindowTextW(h, buf, 256) and buf.value.strip():
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            try:
                ph = k.OpenProcess(0x0410, False, pid.value)
                if ph:
                    b = ctypes.create_unicode_buffer(256)
                    sz = wintypes.DWORD(256)
                    es = k.QueryFullProcessImageNameW(ph, 0, b,
                                                      ctypes.byref(sz))
                    k.CloseHandle(ph)
                    if es and (b.value or "").lower().endswith("dopamine.exe"):
                        titulo = buf.value.strip()
                        vis = bool(u.IsWindowVisible(h))
                        puntos = 0
                        if vis:
                            puntos += 4
                        if " - " in titulo:
                            puntos += 2      # «Artista - Canción»
                        if titulo.lower() not in BASURA:
                            puntos += 1
                        candidatas.append((puntos, h, titulo))
            except Exception:
                pass
        return True

    u.EnumWindows(cb, 0)
    if not candidatas:
        return None, ""
    candidatas.sort(key=lambda c: -c[0])
    return candidatas[0][1], candidatas[0][2]


def _dopamine_pico():
    """Pico de audio de Dopamine (0..1): >0 = está SONANDO de verdad.
    None si no hay medidor disponible."""
    if not _PYCAW:
        return None
    try:
        import comtypes
        comtypes.CoInitialize()
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        pico = None
        for s in AudioUtilities.GetAllSessions():
            try:
                if s.Process and (s.Process.name() or "").lower().startswith("dopamine"):
                    m = s._ctl.QueryInterface(IAudioMeterInformation)
                    v = float(m.GetPeakValue())
                    pico = v if pico is None else max(pico, v)
            except Exception:
                pass
        return pico
    except Exception:
        return None


_DOP_PROG = {"clave": "", "pos": 0.0, "t": 0.0, "playing": False}


def _dopamine_buscar_track(titulo_win):
    """El Track de la SQLite de Dopamine que corresponde al título de su
    ventana («Artista - Título»). Devuelve (path, título, artista, álbum,
    dur_s) o None. La cola (QueuedTrack.IsPlaying/ProgressSeconds) NO
    sirve: Dopamine solo la escribe al pausar o cambiar, así que puede
    estar señalando una canción vieja."""
    if not _DOPAMINE_DB.exists() or not titulo_win:
        return None
    partes = [p.strip() for p in titulo_win.split(" - ") if p.strip()]
    pruebas = []                      # (WHERE, params), de más a menos precisa
    if len(partes) >= 2:
        primero = partes[0].lower()
        resto = " - ".join(partes[1:]).lower()
        pruebas += [
            ("lower(t.TrackTitle) LIKE ? AND lower(t.Artists) LIKE ?",
             (f"%{resto}%", f"%{primero}%")),
            ("lower(t.Artists) LIKE ? AND lower(t.TrackTitle) LIKE ?",
             (f"%{primero}%", f"%{resto}%")),
            ("lower(t.TrackTitle) LIKE ?", (f"%{resto}%",)),
            ("lower(t.Artists) LIKE ?", (f"%{primero}%",)),
        ]
    pruebas.append(("lower(t.TrackTitle) LIKE ? OR lower(t.Artists) LIKE ?",
                    (f"%{titulo_win.lower()}%", f"%{titulo_win.lower()}%")))
    try:
        import sqlite3
        con = sqlite3.connect(f"file:{_DOPAMINE_DB}?mode=ro", uri=True,
                              timeout=2)
        try:
            for where, params in pruebas:
                fila = con.execute(
                    "SELECT t.Path, t.TrackTitle, t.Artists, t.AlbumTitle,"
                    " t.Duration FROM Track t WHERE " + where + " LIMIT 1",
                    params).fetchone()
                if fila:
                    # los artistas vienen como «;A;B;»: se limpian
                    artista = (fila[2] or "").strip().strip(";").replace(";", ", ")
                    return (fila[0] or "", fila[1] or "", artista,
                            fila[3] or "", float(fila[4] or 0) / 1000.0)
        finally:
            con.close()
    except Exception:
        pass
    return None


def _dopamine_ahora(titulo_win, estado):
    """Lo que suena AHORA en Dopamine: (path, título, artista, álbum,
    pos_s, dur_s). La fuente de verdad del «qué» es el título de la
    ventana; la duración sale de la SQLite (Track.Duration). La posición
    se EXTRAPOLA en vivo desde que vimos ese título por primera vez (en
    0 al cambiar de canción) y se congela al pausar — la barra de
    progreso queda clavada al tiempo real."""
    import time as _t
    ahora = _t.monotonic()
    tr = _dopamine_buscar_track(titulo_win)
    if tr:
        path, titulo, artista, album, dur = tr
    else:
        # sin DB: el título de la ventana es «Artista - Título»
        if " - " in titulo_win:
            artista, titulo = titulo_win.split(" - ", 1)
        else:
            artista, titulo = "", titulo_win
        path, album, dur = titulo_win, "", 0.0
    p = _DOP_PROG
    if path != p["clave"]:
        p["clave"] = path          # cambió la canción: posición en 0
        p["pos"] = 0.0
        p["t"] = ahora
    playing = (estado == "playing")
    if playing and p["playing"]:
        p["pos"] += ahora - p["t"]     # siguió sonando: avanzo el tiempo real
    # si estaba pausada y reanuda, o está pausada, la posición se congela
    p["t"] = ahora
    p["playing"] = playing
    pos = min(p["pos"], dur) if dur > 0 else p["pos"]
    return path, titulo, artista, album, pos, dur


def _info_dopamine():
    """music_info() para Dopamine (no tiene SMTC): el título de su
    ventana («Artista - Título») dice QUÉ suena; la SQLite da duración,
    álbum y portada (por Path, vía caché CoverArt); el medidor de audio
    dice si suena; la posición se extrapola en vivo (ver
    _dopamine_ahora) porque la cola de la DB está desactualizada."""
    hwnd, titulo_win = _dopamine_ventana()
    if not hwnd or not titulo_win or " - " not in titulo_win:
        # sin ventana o sin «Artista - Título»: no hay nada sonando
        return {"sonando": False, "titulo": "", "artista": "", "album": "",
                "estado": "stopped", "pos": 0, "dur": 0, "portada": "",
                "color": "", "app": ""}
    pico = _dopamine_pico()
    if pico is None:
        estado = "playing"          # sin medidor: asumir sonando
    else:
        estado = "playing" if pico > 0.005 else "paused"
    path, titulo, artista, album, pos, dur = _dopamine_ahora(titulo_win, estado)
    portada = _dopamine_portada(path, artista, titulo)
    return {"sonando": estado == "playing", "titulo": titulo,
            "artista": artista, "album": album, "estado": estado,
            "pos": round(pos, 1), "dur": round(dur, 1),
            "portada": portada, "color": _color_dominante(portada),
            "app": "Dopamine"}


_DOPAMINE_DB = Path(os.environ.get("APPDATA", "")) / "Dopamine" / "Dopamine.db"
_DOPAMINE_COVERS = Path(os.environ.get("APPDATA", "")) / "Dopamine" / "Cache" / "CoverArt"
_PORTADA_CACHE = {}


def _dopamine_portada(path="", artista="", titulo=""):
    """La portada del álbum que suena en Dopamine, sacada de SU caché:
    Dopamine guarda las portadas como album-{guid}.jpg y su SQLite
    (Track.Path → AlbumKey → AlbumArtwork.ArtworkID) dice el guid.
    Se busca primero por Path exacto (la fila que suena) y, si falla,
    por LIKE en título/artista. '' si no hay ninguna."""
    if not _DOPAMINE_DB.exists() or not _DOPAMINE_COVERS.exists():
        return ""
    clave = ((path or ""), (artista or "").strip().lower(),
             (titulo or "").strip().lower())
    if clave in _PORTADA_CACHE:
        return _PORTADA_CACHE[clave]
    ruta = ""
    try:
        import sqlite3
        con = sqlite3.connect(f"file:{_DOPAMINE_DB}?mode=ro", uri=True,
                              timeout=2)
        try:
            filas = []
            if clave[0]:
                # la fila que está sonando, por su path exacto
                filas += con.execute(
                    "SELECT a.ArtworkID FROM Track t "
                    "JOIN AlbumArtwork a ON a.AlbumKey = t.AlbumKey "
                    "WHERE t.Path = ? LIMIT 4", (clave[0],)).fetchall()
            sql = ("SELECT a.ArtworkID FROM Track t "
                   "JOIN AlbumArtwork a ON a.AlbumKey = t.AlbumKey ")
            if clave[2]:
                filas += con.execute(sql +
                                     "WHERE lower(t.TrackTitle) LIKE ? "
                                     "LIMIT 8", (f"%{clave[2]}%",)).fetchall()
            if clave[1]:
                filas += con.execute(sql + "WHERE lower(t.Artists) LIKE ? "
                                     "LIMIT 8", (f"%{clave[1]}%",)).fetchall()
            for (artwork,) in filas:
                aid = (artwork or "").strip()
                if not aid:
                    continue
                if not aid.startswith("album-"):    # el ArtworkID de la
                    aid = "album-" + aid             # DB ya trae el prefijo
                for ext in (".jpg", ".jpeg", ".png"):
                    p = _DOPAMINE_COVERS / (aid + ext)
                    if p.is_file() and p.stat().st_size > 100:
                        ruta = str(p)
                        break
                if ruta:
                    break
        finally:
            con.close()
    except Exception:
        ruta = ""
    _PORTADA_CACHE[clave] = ruta
    if len(_PORTADA_CACHE) > 40:      # no crecer para siempre
        _PORTADA_CACHE.pop(next(iter(_PORTADA_CACHE)))
    return ruta


def _sesion_de(mgr, palabra):
    """La sesión SMTC de una app concreta (p. ej. «dopamine»)."""
    try:
        for s in mgr.get_sessions():
            try:
                app = (s.source_app_user_model_id or "").lower()
            except Exception:
                app = ""
            if palabra in app:
                return s
    except Exception:
        pass
    return None


def dopamine_play():
    """«Pon música»: abre DOPAMINE (el reproductor de Dante) y le da play
    con la TECLA MULTIMEDIA — así Dopamine sigue justo donde lo dejó.
    Si ya está sonando, no toca nada."""
    pico = _dopamine_pico()
    if pico is not None and pico > 0.005:
        return "Dopamine ya estaba al aire, señor."
    hwnd, _ = _dopamine_ventana()
    if not hwnd:
        ruta = _find_app("dopamine")
        if not ruta:
            return ("No encontré Dopamine instalado, señor. Instálalo o "
                    "revisa su ruta en APP_PATHS de tools.py.")
        try:
            subprocess.Popen([ruta], cwd=os.path.dirname(ruta))
        except Exception as exc:
            return f"No pude abrir Dopamine: {exc}"
        # esperar a que el proceso levante (carga su colección)
        for _ in range(20):                 # ~10 s
            time.sleep(0.5)
            if _dopamine_ventana()[0] or _dopamine_pico() is not None:
                break
    _tecla_media(0xB3)                      # VK_MEDIA_PLAY_PAUSE
    time.sleep(0.8)
    info = _info_dopamine()
    tit = info.get("titulo") if isinstance(info, dict) else ""
    return ("Música al aire por Dopamine, señor."
            + (f" Sigue con «{tit}»." if tit else ""))


def open_app(name):
    original = name.strip().lower()
    exe = APP_ALIASES.get(original, original)
    exe = APP_ALIASES.get(exe, exe)  # por si un alias apunta a otro alias
    ruta = _find_app(exe)
    if ruta is None:
        # antes decía "Abriendo..." aunque `start` fallara en silencio
        return (f"No encontré '{name}' instalada en el PC. "
                f"Si sí está, agrega su ruta exacta en APP_PATHS de tools.py.")
    subprocess.Popen(["cmd", "/c", "start", "", ruta])
    return f"Abriendo {name}."


def open_website(url):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return f"Abriendo {url}."


def search_web(query):
    webbrowser.open("https://www.google.com/search?q=" + query.replace(" ", "+"))
    return f"Buscando '{query}' en Google."


def play_youtube(query):
    webbrowser.open("https://www.youtube.com/results?search_query=" + query.replace(" ", "+"))
    return f"Buscando '{query}' en YouTube."


def system_status():
    cpu = psutil.cpu_percent(interval=0.5)
    ram = psutil.virtual_memory()
    root = "C:\\" if os.name == "nt" else "/"
    disk = psutil.disk_usage(root)
    battery = psutil.sensors_battery()
    partes = [
        f"CPU al {cpu:.0f}%.",
        f"RAM: {ram.used / 1e9:.1f} de {ram.total / 1e9:.1f} GB en uso ({ram.percent:.0f}%).",
        f"Disco principal al {disk.percent:.0f}% de capacidad.",
    ]
    if battery is not None:
        estado = "enchufado" if battery.power_plugged else "con batería"
        partes.append(f"Batería al {battery.percent}%, {estado}.")
    return " ".join(partes)


def organize_desktop():
    escritorio = _desktop_path()
    categorias = {
        "Imágenes": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"},
        "Documentos": {".pdf", ".docx", ".doc", ".txt", ".xlsx", ".pptx", ".csv"},
        "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
        "Otros": set(),
    }
    movidos = 0
    rutas = []   # (destino, origen) para poder deshacer
    for archivo in escritorio.iterdir():
        if not archivo.is_file() or archivo.suffix.lower() == ".lnk":
            continue  # los accesos directos NO se tocan
        carpeta = next(
            (cat for cat, exts in categorias.items() if archivo.suffix.lower() in exts),
            "Otros",
        )
        destino_dir = escritorio / "Organizado" / carpeta
        destino_dir.mkdir(parents=True, exist_ok=True)
        destino = destino_dir / archivo.name
        i = 1
        while destino.exists():
            destino = destino_dir / f"{archivo.stem} ({i}){archivo.suffix}"
            i += 1
        archivo.replace(destino)
        rutas.append((destino, archivo))
        movidos += 1

    if movidos:
        def _devolver():
            for destino, origen in reversed(rutas):
                if destino.exists():
                    destino.replace(origen)
        _registrar_undo(f"organizar el escritorio ({movidos} archivos)", _devolver)
    return (f"Escritorio organizado: {movidos} archivos movidos a la carpeta 'Organizado'. "
            f"Los accesos directos no los toqué. Di «deshaz eso» si te arrepientes.")


def set_reminder(message, when):
    """`when` en formato 'YYYY-MM-DD HH:MM' (24 horas)."""
    objetivo = datetime.datetime.strptime(when, "%Y-%m-%d %H:%M")
    delay = (objetivo - datetime.datetime.now()).total_seconds()
    if delay <= 0:
        return "Esa hora ya pasó, señor. Aún no domino los recordatorios del pasado."
    cancelar = threading.Event()
    threading.Thread(target=_disparar_recordatorio,
                     args=(delay, message, cancelar), daemon=True).start()
    _registrar_undo(f"recordatorio «{message}» del {when}",
                    lambda: cancelar.set())
    return f"Recordatorio listo para el {when}: «{message}». Di «deshaz eso» para cancelarlo."


def _disparar_recordatorio(delay, message, cancelar=None):
    if cancelar is not None:
        if cancelar.wait(max(0, delay)):   # True = lo deshicieron
            return
    else:
        time.sleep(max(0, delay))
    estado.set_aviso(f"⏰ {message}")
    if not _DND["on"]:                      # en No Molestar: solo visual
        if _WINDOWS:
            for _ in range(2):
                winsound.Beep(880, 300)
                time.sleep(0.1)
        _avisar_suave(f"Recordatorio: {message}")


def set_volume(percent):
    percent = max(0, min(100, int(percent)))
    # camino A: control fino por COM (si está pycaw instalado)
    if _PYCAW:
        try:
            import comtypes
            comtypes.CoInitialize()  # el pipeline corre en un hilo: COM se arma AHÍ
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)
            anterior = round(volume.GetMasterVolumeLevelScalar() * 100)
            volume.SetMasterVolumeLevelScalar(percent / 100.0, None)
            _registrar_undo(f"volumen al {percent}% (antes {anterior}%)",
                            lambda: volume.SetMasterVolumeLevelScalar(anterior / 100.0, None))
            return f"Volumen al {percent}%."
        except Exception as exc:
            print(f"[volumen COM falló: {type(exc).__name__}: {exc}] → teclas multimedia")
    # camino B: teclas de volumen del teclado — cero dependencias
    try:
        return _volumen_por_teclas(percent)
    except Exception:
        return ("No pude ajustar el volumen. Para control exacto instala: "
                "py -3.12 -m pip install pycaw comtypes")


def _volumen_por_teclas(percent):
    """Presiona las teclas multimedia: baja al mínimo y sube al objetivo.

    Windows mueve el volumen 2% por pulsación → 50 bajadas = 0%,
    luego percent//2 subidas = el nivel pedido. No necesita nada instalado.
    """
    import ctypes
    user32 = ctypes.windll.user32
    VK_UP, VK_DOWN, KEYUP = 0xAF, 0xAE, 0x0002

    def press(vk, n):
        for _ in range(n):
            user32.keybd_event(vk, 0, 0, 0)
            user32.keybd_event(vk, 0, KEYUP, 0)
            time.sleep(0.012)

    press(VK_DOWN, 50)                  # al 0%
    press(VK_UP, max(0, percent) // 2)  # 2% por pulsación → objetivo
    return f"Volumen al {percent}%."


def create_note(text):
    fecha = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    linea = f"[{fecha}] {text}"
    with open(NOTES_FILE, "a", encoding="utf-8") as archivo:
        archivo.write(linea + "\n")
    _registrar_undo(f"nota «{text}»",
                    lambda: _quitar_ultima_linea(NOTES_FILE, linea))
    return f"Nota guardada en {NOTES_FILE}."


def open_folder(name):
    clave = name.strip().lower()
    ruta = FOLDER_ALIASES.get(clave)
    if ruta is None:
        # también acepta rutas completas: "C:\Users\Dante\Music\canciones"
        candidato = Path(name.strip().strip('"'))
        if candidato.exists():
            os.startfile(candidato)
            return f"Abriendo {candidato}."
        return ("No conozco esa carpeta. Manejo: escritorio, descargas, "
                "documentos, imagenes, videos, musica, canciones — "
                "o pásame la ruta completa.")
    if not ruta.exists():
        return "Esa carpeta no existe en este equipo."
    os.startfile(ruta)
    return f"Abriendo {name}."


def play_local_music(folder="canciones"):
    """Pone una canción AL AZAR de una carpeta de música del PC."""
    clave = folder.strip().lower().strip('"')
    base = FOLDER_ALIASES.get(clave)
    if base is None:
        candidato = Path(folder.strip().strip('"'))
        base = candidato if candidato.exists() else (Path.home() / "Music" / clave)
    if base is None or not base.exists():
        return (f"No encontré la carpeta '{folder}'. Prueba con: canciones, "
                "musica, o una ruta completa.")
    canciones = [f for f in base.iterdir() if f.is_file()
                 and f.suffix.lower() in AUDIO_EXTS]
    if not canciones:
        return f"No encontré archivos de audio en {base}."
    elegida = random.choice(canciones)
    os.startfile(elegida)  # la abre con tu reproductor predeterminado
    return f"Reproduciendo {elegida.stem}, de la carpeta {base.name}."


def show_desktop():
    """Minimiza todo y muestra el escritorio (como Win+D)."""
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "(New-Object -ComObject Shell.Application).ToggleDesktop()"],
        capture_output=True, timeout=15,
    )
    return "Mostrando el escritorio."


# ═══════════════════════ Búsqueda silenciosa + documentos ═══════════════════════

_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def _limpiar_html(s):
    """Quita etiquetas y entidades para dejar texto legible."""
    s = re.sub(r"<[^>]+>", " ", s)
    for viejo, nuevo in (("&amp;", "&"), ("&quot;", '"'), ("&#x27;", "'"),
                        ("&#39;", "'"), ("&nbsp;", " "), ("&lt;", "<"),
                        ("&gt;", ">")):
        s = s.replace(viejo, nuevo)
    return re.sub(r"\s+", " ", s).strip()


def search_online(query):
    """Busca en internet SIN abrir el navegador y devuelve los hallazgos.

    El mayordomo lee el resumen en voz alta mientras el usuario sigue
    haciendo lo suyo: nada de ventanas que roben el foco.
    """
    import requests
    q = (query or "").strip()
    if not q:
        return "No me dijiste qué buscar."

    # camino A: DuckDuckGo en HTML (sin key, sin abrir nada)
    try:
        r = requests.post("https://html.duckduckgo.com/html/", data={"q": q},
                          headers=_UA, timeout=12)
        r.raise_for_status()
        titulos = re.findall(r'class="result__a"[^>]*>(.*?)</a>', r.text, re.S)
        frag = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', r.text, re.S)
        hallazgos = [f"{_limpiar_html(t)} — {_limpiar_html(f)}"
                     for t, f in zip(titulos, frag) if _limpiar_html(f)]
        if hallazgos:
            return ("HALLAZGOS para '" + q + "':\n- " + "\n- ".join(hallazgos[:4]) +
                    "\nResúmelos en 2-3 frases habladas y diceselo al usuario.")
    except Exception as exc:
        print(f"[búsqueda DDG falló: {type(exc).__name__}] → probando Wikipedia")

    # camino B: Wikipedia en español (API pública, sin key)
    try:
        r = requests.get("https://es.wikipedia.org/w/api.php", headers=_UA,
                         params={"action": "query", "list": "search",
                                 "srsearch": q, "srlimit": "3", "format": "json"},
                         timeout=12)
        datos = r.json().get("query", {}).get("search", [])
        hallazgos = [f"{d.get('title')} — {_limpiar_html(d.get('snippet', ''))}"
                     for d in datos]
        if hallazgos:
            return ("HALLAZGOS (Wikipedia) para '" + q + "':\n- " +
                    "\n- ".join(hallazgos) +
                    "\nResúmelos en 2-3 frases habladas y diceselo al usuario.")
    except Exception as exc:
        print(f"[búsqueda Wikipedia falló: {type(exc).__name__}]")

    return ("No pude completar la búsqueda (revisa el internet). "
            "Responde de tu propio conocimiento y avísale al usuario.")


_FUENTES = {"comic sans": "Comic Sans MS", "comic": "Comic Sans MS",
            "arial": "Arial", "calibri": "Calibri", "times": "Times New Roman",
            "courier": "Courier New", "consolas": "Consolas", "verdana": "Verdana"}


def create_document(content, font="Calibri", size=11, filename=None):
    """Crea un documento Word con el texto, la fuente y el tamaño pedidos.

    filename puede ser un nombre ('hola.docx') o una ruta completa del PC.
    Si python-docx no está instalado, genera un .rtf que Word abre igual
    respetando fuente y tamaño.
    """
    contenido = content or ""
    fuente = _FUENTES.get((font or "Calibri").strip().lower(), font or "Calibri")
    try:
        tam = max(6, min(400, int(size or 11)))
    except (TypeError, ValueError):
        tam = 11

    # ¿dónde se guarda? sin nombre → Escritorio con sello de hora;
    # carpeta existente → adentro; nombre o ruta completa → tal cual
    destino = None
    if filename and str(filename).strip():
        cand = Path(str(filename).strip().strip('"'))
        if cand.exists() and cand.is_dir():
            destino = cand / "documento_JARVIS.docx"
        else:
            destino = cand
    if destino is None:
        sello = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        destino = Path(_desktop_path()) / f"documento_JARVIS_{sello}"
    if not destino.suffix:
        destino = destino.with_suffix(".docx")

    try:
        from docx import Document
        from docx.shared import Pt
        doc = Document()
        p = doc.add_paragraph()
        run = p.add_run(contenido)
        run.font.name = fuente
        run.font.size = Pt(tam)
        destino.parent.mkdir(parents=True, exist_ok=True)  # ubicación nueva
        doc.save(str(destino))
        os.startfile(str(destino))          # lo abre para que lo vea
        _registrar_undo(f"documento {destino.name}",
                        lambda: os.remove(str(destino)))
        return (f"Documento creado en {destino} (fuente {fuente}, {tam} pt) "
                "y abierto. Di «deshaz eso» para borrarlo.")
    except ImportError:
        pass                                  # sin python-docx → RTF
    except Exception as exc:
        return f"No pude crear el documento: {type(exc).__name__}: {exc}"

    # plan B: RTF (cero dependencias, Word lo abre con la fuente puesta)
    destino = destino.with_suffix(".rtf")
    esc = contenido.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
    rtf = ("{\\rtf1\\ansi{\\fonttbl{\\f0 " + fuente + ";}}\n"
           f"\\fs{tam * 2} {esc}\\par\n}}")
    destino.parent.mkdir(parents=True, exist_ok=True)  # ubicación nueva
    with open(destino, "w", encoding="utf-8") as f:
        f.write(rtf)
    os.startfile(str(destino))
    _registrar_undo(f"documento {destino.name}",
                    lambda: os.remove(str(destino)))
    return (f"Documento creado en {destino} (fuente {fuente}, {tam} pt, "
            "formato RTF) y abierto. Di «deshaz eso» para borrarlo.")


# ═══════════════════════ Memoria duradera de Jarvis ═══════════════════════

MEMORY_FILE = Path.home() / "jarvis_memoria.txt"


def remember(text):
    """Guarda un recuerdo duradero: Dante lo manda y Jarvis no lo olvida."""
    dato = (text or "").strip()
    if not dato:
        return "No me dijiste qué recordar."
    fecha = datetime.datetime.now().strftime("%Y-%m-%d")
    linea = f"[{fecha}] {dato}"
    with open(MEMORY_FILE, "a", encoding="utf-8") as f:
        f.write(linea + "\n")
    _registrar_undo(f"recuerdo «{dato}»",
                    lambda: _quitar_ultima_linea(MEMORY_FILE, linea))
    return f"Guardado en mi memoria para siempre: '{dato}'. Di «deshaz eso» si fue un error."


def leer_memoria(n=30):
    """Las últimas n líneas de memoria (las inyecta el prompt de cada sesión)."""
    if not MEMORY_FILE.exists():
        return []
    with open(MEMORY_FILE, encoding="utf-8") as f:
        lineas = [l.rstrip() for l in f if l.strip()]
    return lineas[-n:]


# ═══════════════════════ Deshacer: la herramienta undo ═══════════════════════

_UNDO = []   # pila de (descripción, callable que revierte)


def _registrar_undo(desc, accion):
    """Apila la reversión de lo último hecho (máx 20 pasos)."""
    _UNDO.append((desc, accion))
    if len(_UNDO) > 20:
        _UNDO.pop(0)


def _quitar_ultima_linea(ruta, linea):
    """Borra la última línea que coincida con `linea` en un archivo de texto."""
    with open(ruta, encoding="utf-8") as f:
        lineas = f.readlines()
    for i in range(len(lineas) - 1, -1, -1):
        if lineas[i].rstrip("\n") == linea.rstrip("\n"):
            del lineas[i]
            break
    with open(ruta, "w", encoding="utf-8") as f:
        f.writelines(lineas)


def undo():
    """Deshace la última acción reversible (una a la vez, la más reciente)."""
    if not _UNDO:
        return "No tengo nada que deshacer, señor."
    desc, accion = _UNDO.pop()
    try:
        accion()
        return f"Deshecho: {desc}."
    except Exception as exc:
        return (f"Intenté deshacer '{desc}' pero falló: {type(exc).__name__}: "
                f"{exc}. Quizá lo tienes abierto — ciérralo y reintenta.")


# ═══════════════════ Modo CLI: código, archivos y cálculos ═══════════════════

_EXT_POR_LENGUAJE = {
    "python": ".py", "py": ".py", "javascript": ".js", "js": ".js",
    "html": ".html", "css": ".css", "batch": ".bat", "bat": ".bat",
    "java": ".java", "c": ".c", "cpp": ".cpp", "c++": ".cpp",
    "json": ".json", "texto": ".txt", "txt": ".txt", "markdown": ".md",
}

SCRIPTS_DIR = Path.home() / "nexus_scripts"


def create_code(filename, content, language="python"):
    """Escribe un archivo de código en el Escritorio (o ruta pedida)."""
    nombre = (filename or "").strip().strip('"')
    if not nombre:
        sello = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        nombre = f"script_nexus_{sello}"
    destino = Path(nombre)
    if not destino.is_absolute():
        destino = Path(_desktop_path()) / destino
    ext = _EXT_POR_LENGUAJE.get((language or "python").strip().lower(), "")
    if not destino.suffix:                      # sin extensión → la del lenguaje
        destino = destino.with_suffix(ext or ".py")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(content or "", encoding="utf-8")
    _registrar_undo(f"código {destino.name}", lambda: os.remove(str(destino)))
    try:
        os.startfile(str(destino))              # lo abre con tu editor
    except Exception:
        pass
    return (f"Código {language} escrito en {destino} y abierto. "
            f"Di «deshaz eso» para borrarlo.")


def read_file(path):
    """Lee un archivo de texto y devuelve su contenido para analizarlo."""
    candidato = Path((path or "").strip().strip('"').replace("~", str(Path.home())))
    if not candidato.is_absolute():
        candidato = Path(_desktop_path()) / candidato
    if not candidato.exists():
        return f"No existe: {candidato}. Pásame la ruta completa."
    try:
        contenido = candidato.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return f"No pude leer {candidato}: {type(exc).__name__}: {exc}"
    if len(contenido) > 8000:
        return (f"{candidato} ({len(contenido)} caracteres) — primeros 8000:\n"
                + contenido[:8000])
    return f"{candidato}:\n{contenido}"


def run_python(code, filename=None):
    """Escribe y EJECUTA un script de Python; devuelve su salida."""
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    sello = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    destino = SCRIPTS_DIR / (filename or f"run_{sello}").strip().strip('"')
    if not destino.suffix:
        destino = destino.with_suffix(".py")
    destino.write_text(code or "", encoding="utf-8")
    import subprocess
    import sys
    try:
        r = subprocess.run(
            [sys.executable, str(destino)],
            capture_output=True, text=True, timeout=25,
            encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return f"El script {destino.name} no terminó en 25 s — lo detuve."
    salida = (r.stdout or "").strip()
    error = (r.stderr or "").strip()
    resumen = []
    if salida:
        resumen.append(salida[:1500])
    if error:
        resumen.append("ERRORES:\n" + error[:800])
    _registrar_undo(f"script {destino.name}", lambda: os.remove(str(destino)))
    if not resumen:
        return f"Script {destino.name} ejecutado: corrió limpio (sin salida)."
    return f"Script {destino.name} ejecutado:\n" + "\n".join(resumen)


def calculate(expression):
    """Calcula una expresión matemática de forma EXACTA (no a ojo).

    Acepta números, + - * / // % **, paréntesis y funciones:
    sqrt, sin, cos, tan, log, log10, exp, abs, round, pi, e.
    """
    import ast
    import math
    expr = (expression or "").strip()
    if not expr:
        return "No me diste nada que calcular."
    funciones = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos,
                 "tan": math.tan, "log": math.log, "log10": math.log10,
                 "exp": math.exp, "abs": abs, "round": round}
    constantes = {"pi": math.pi, "e": math.e}

    def _eval(nodo):
        if isinstance(nodo, ast.Expression):
            return _eval(nodo.body)
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, (int, float)):
            return nodo.value
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) \
                and nodo.func.id in funciones:
            return funciones[nodo.func.id](*[_eval(a) for a in nodo.args])
        if isinstance(nodo, ast.BinOp):
            izq, der = _eval(nodo.left), _eval(nodo.right)
            if isinstance(nodo.op, ast.Add):
                return izq + der
            if isinstance(nodo.op, ast.Sub):
                return izq - der
            if isinstance(nodo.op, ast.Mult):
                return izq * der
            if isinstance(nodo.op, ast.Div):
                return izq / der
            if isinstance(nodo.op, ast.FloorDiv):
                return izq // der
            if isinstance(nodo.op, ast.Mod):
                return izq % der
            if isinstance(nodo.op, ast.Pow):
                return izq ** der
        if isinstance(nodo, ast.UnaryOp) and isinstance(nodo.op, (ast.USub, ast.UAdd)):
            v = _eval(nodo.operand)
            return -v if isinstance(nodo.op, ast.USub) else v
        raise ValueError(f"no entiendo esa parte: {ast.dump(nodo)[:60]}")

    try:
        for nombre, valor in constantes.items():
            expr = re.sub(rf"\b{nombre}\b", f"({valor!r})", expr)
        arbol = ast.parse(expr.replace("^", "**"), mode="eval")
        resultado = _eval(arbol)
        bonito = f"{resultado:.10f}".rstrip("0").rstrip(".") \
            if isinstance(resultado, float) else str(resultado)
        return f"{expression} = {bonito}"
    except Exception as exc:
        return (f"No pude calcular '{expression}': {exc}. "
                "Usa números, + - * / paréntesis, sqrt, pi...")


def list_files(folder="escritorio"):
    """Lista lo que hay en una carpeta (escritorio, descargas, música...)."""
    clave = (folder or "escritorio").strip().lower().strip('"')
    alias = FOLDER_ALIASES.get(clave)
    if alias is not None:
        base = Path(alias)
    else:
        candidato = Path((folder or "").strip().strip('"').replace("~", str(Path.home())))
        base = candidato if candidato.exists() else None
    if base is None or not base.exists():
        return (f"No conozco esa carpeta. Manejo: {', '.join(FOLDER_ALIASES)} "
                "— o pásame la ruta completa.")
    entradas = sorted(base.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    if not entradas:
        return f"{base} está vacía."
    lineas = []
    for e in entradas[:50]:
        lineas.append(("📁 " if e.is_dir() else "📄 ") + e.name)
    if len(entradas) > 50:
        lineas.append(f"… y {len(entradas) - 50} más")
    return f"En {base} hay {len(entradas)} elementos:\n" + "\n".join(lineas)


def look_screen():
    """LOS OJOS DE NEXUS: captura la pantalla y la deja lista para que el
    cerebro la VEA como imagen (la ruta va con prefijo CAPTURA: y llm.py
    la convierte en imagen para el modelo con visión)."""
    try:
        from PIL import ImageGrab
    except ImportError:
        return ("No tengo ojos todavía: falta Pillow. Instálalo con "
                "`py -3.12 -m pip install Pillow` y reiníciame.")
    try:
        try:
            img = ImageGrab.grab(all_screens=True)   # todos los monitores
        except TypeError:
            img = ImageGrab.grab()                   # PIL viejo: monitor 1
    except Exception as exc:
        return f"No pude capturar la pantalla: {exc}"

    # achicar para que la imagen no pese una tonelada en el contexto
    if img.width > 1280:
        escala = 1280 / img.width
        img = img.resize((1280, max(1, int(img.height * escala))))
    temp = Path(os.environ.get("TEMP", tempfile.gettempdir()))
    # limpiar capturas viejas de NEXUS para no llenar el disco
    for vieja in temp.glob("nexus_vista_*.jpg"):
        try:
            vieja.unlink()
        except OSError:
            pass
    ruta = temp / f"nexus_vista_{int(time.time() * 1000)}.jpg"
    try:
        img.convert("RGB").save(str(ruta), "JPEG", quality=72)
    except Exception as exc:
        return f"Capturé la pantalla pero no pude guardarla: {exc}"
    return f"CAPTURA:{ruta}"


# ═══════════════════ MODO TROKO: tareas, hábitos y enfoque ═══════════════════

TAREAS_PATH = Path.home() / "nexus_tareas.json"
HABITOS_PATH = Path.home() / "nexus_habitos.json"
_FOCO = {"cancelar": None, "total": 0}   # Event y duración del foco activo


def _leer_json(ruta, defecto):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except Exception:
        return defecto


def _guardar_json(ruta, datos):
    Path(ruta).write_text(
        json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")


def _aviso(texto):
    """Notificación que aparece en la isla de la GUI."""
    try:
        estado.set_aviso(texto)
    except Exception:
        pass


# ── Tareas ──────────────────────────────────────────────────────────
def add_task(text):
    texto = (text or "").strip().strip('"')
    if not texto:
        return "¿Qué tarea quiero anotar?"
    datos = _leer_json(TAREAS_PATH, {"pendientes": [], "hechas": []})
    datos["pendientes"].append(texto)
    _guardar_json(TAREAS_PATH, datos)
    _aviso("✓ Anotado")
    _registrar_undo(f"tarea «{texto}»",
                    lambda: (_guardar_json(TAREAS_PATH, _sacar_ultima(
                        TAREAS_PATH, "pendientes")), _aviso("Deshago ✓")))
    return (f"Anotado: «{texto}». Tienes {len(datos['pendientes'])} "
            "tareas pendientes.")


def _sacar_ultima(ruta, campo):
    """Quita el último elemento de `campo` (para deshacer tareas)."""
    datos = _leer_json(ruta, {"pendientes": [], "hechas": []})
    if datos[campo]:
        datos[campo].pop()
    return datos


def complete_task(match):
    datos = _leer_json(TAREAS_PATH, {"pendientes": [], "hechas": []})
    pend = datos["pendientes"]
    if not pend:
        return "No tienes tareas pendientes. Día limpio, señor."
    clave = (match or "").strip().lower()
    idx = None
    if clave.isdigit():
        n = int(clave)
        if 1 <= n <= len(pend):
            idx = n - 1
    if idx is None:
        for i, t in enumerate(pend):
            if clave and (clave in t.lower() or t.lower() in clave):
                idx = i
                break
    if idx is None:
        return f"No encontré «{match}». Pendientes: {', '.join(pend)}"
    hecha = pend.pop(idx)
    datos.setdefault("hechas", []).append(
        {"texto": hecha, "fecha": datetime.date.today().isoformat()})
    _guardar_json(TAREAS_PATH, datos)
    _aviso("✓ Hecho")
    try:
        record_stat("tareas")
    except Exception:
        pass
    _registrar_undo(f"completar «{hecha}»",
                    lambda: (_guardar_json(TAREAS_PATH, _recuperar_tarea(hecha)),
                             _aviso("Deshago ✓")))
    return (f"Hecho: «{hecha}». Te quedan {len(pend)} pendientes."
            if pend else f"Hecho: «{hecha}». ¡Todo limpio, señor!")


def _recuperar_tarea(texto):
    """Devolver una tarea completada a pendientes (para deshacer)."""
    datos = _leer_json(TAREAS_PATH, {"pendientes": [], "hechas": []})
    if texto in datos["pendientes"]:
        return datos
    datos["pendientes"].append(texto)
    return datos


def list_tasks():
    datos = _leer_json(TAREAS_PATH, {"pendientes": [], "hechas": []})
    pend = datos["pendientes"]
    if not pend:
        return "No tienes tareas pendientes."
    hoy = datetime.date.today().isoformat()
    hechas_hoy = sum(1 for h in datos.get("hechas", []) if h.get("fecha") == hoy)
    lineas = [f"  {i + 1}. {t}" for i, t in enumerate(pend)]
    return (f"Tienes {len(pend)} pendientes (y {hechas_hoy} hechas hoy):\n"
            + "\n".join(lineas))


def uncomplete_task(match):
    """Devuelve una tarea HECHA a pendientes (missclick / error)."""
    datos = _leer_json(TAREAS_PATH, {"pendientes": [], "hechas": []})
    hechas = datos.get("hechas", [])
    if not hechas:
        return "No tienes tareas hechas que descompletar."
    clave = (match or "").strip().lower()
    idx = None
    if clave.isdigit():
        n = int(clave)
        if 1 <= n <= len(hechas):
            idx = n - 1
    if idx is None:
        for i, h in enumerate(hechas):
            texto = h.get("texto", "") if isinstance(h, dict) else str(h)
            if clave and (clave in texto.lower() or texto.lower() in clave):
                idx = i
                break
    if idx is None:
        return ("No encontré esa tarea hecha. Últimas hechas: "
                + ", ".join((h.get("texto", "") if isinstance(h, dict)
                             else str(h)) for h in hechas[-5:]))
    h = hechas.pop(idx)
    texto = h.get("texto", "") if isinstance(h, dict) else str(h)
    datos["pendientes"].append(texto)
    _guardar_json(TAREAS_PATH, datos)
    _aviso("↩ Pendiente otra vez")
    _registrar_undo(f"descompletar «{texto}»",
                    lambda: (_guardar_json(TAREAS_PATH, _sacar_ultima(
                        TAREAS_PATH, "pendientes")), _aviso("Deshago ✓")))
    return f"De vuelta a pendientes: «{texto}»."


def delete_task(match):
    """BORRA una tarea (pendiente o hecha) de la lista (undo la revive)."""
    datos = _leer_json(TAREAS_PATH, {"pendientes": [], "hechas": []})
    clave = (match or "").strip().lower()
    # primero entre las pendientes
    for i, t in enumerate(datos["pendientes"]):
        if clave and (clave in t.lower() or t.lower() in clave):
            borrada = datos["pendientes"].pop(i)
            _guardar_json(TAREAS_PATH, datos)
            _aviso("✕ Tarea borrada")
            _registrar_undo(f"borrado de «{borrada}»",
                            lambda b=borrada: (_guardar_json(
                                TAREAS_PATH, _recuperar_tarea(b)),
                                _aviso("Deshago ✓")))
            return f"Borré la tarea «{borrada}»."
    # si no, entre las hechas
    for i, h in enumerate(datos.get("hechas", [])):
        texto = h.get("texto", "") if isinstance(h, dict) else str(h)
        if clave and (clave in texto.lower() or texto.lower() in clave):
            datos["hechas"].pop(i)
            _guardar_json(TAREAS_PATH, datos)
            _aviso("✕ Tarea borrada")
            _registrar_undo(f"borrado de «{texto}»",
                            lambda: (_aviso("Deshago ✓"),))
            return f"Borré la tarea hecha «{texto}»."
    if datos["pendientes"]:
        return ("No la encontré. Pendientes: "
                + ", ".join(datos["pendientes"]))
    return "No tengo tareas que borrar."


# ── Hábitos con rachas ──────────────────────────────────────────────
def _racha_habito(habito):
    """Días consecutivos cumplidos. Si hoy aún no cumple, cuenta desde ayer."""
    dias = habito.get("dias", {})
    meta = habito.get("meta", 1)
    hoy = datetime.date.today()
    if dias.get(str(hoy), 0) < meta:
        hoy -= datetime.timedelta(days=1)
    racha = 0
    while dias.get(str(hoy), 0) >= meta:
        racha += 1
        hoy -= datetime.timedelta(days=1)
    return racha


def _habitologia():
    return _leer_json(HABITOS_PATH, {})


def add_habit(name, goal=1):
    nombre = (name or "").strip().strip('"')
    if not nombre:
        return "¿Cómo se llama el hábito?"
    meta = max(1, min(50, int(float(goal or 1))))
    datos = _habitologia()
    clave = nombre.lower()
    if clave in datos:
        return f"«{nombre}» ya existe: {datos[clave]['dias'].get(str(datetime.date.today()), 0)} de {datos[clave]['meta']} hoy."
    datos[clave] = {"nombre": nombre, "meta": meta, "dias": {}}
    _guardar_json(HABITOS_PATH, datos)
    _aviso("✓ Hábito nuevo")
    return f"Hábito «{nombre}» creado: meta de {meta} por día. Di «registrar {nombre}» cada vez que lo cumplas."


def _habito_por_nombre(name):
    datos = _habitologia()
    clave = (name or "").strip().lower()
    if clave in datos:
        return datos, clave
    for k, h in datos.items():
        if clave and (clave in k or clave in h.get("nombre", "").lower()):
            return datos, k
    return datos, None


def check_habit(name, count=1):
    datos, clave = _habito_por_nombre(name)
    if clave is None:
        habitos = ", ".join(h["nombre"] for h in datos.values()) or "ninguno aún"
        return f"No conozco ese hábito. Tienes: {habitos}."
    h = datos[clave]
    hoy = str(datetime.date.today())
    antes = h.get("dias", {}).get(hoy, 0)
    cuantos = max(1, min(20, int(float(count or 1))))
    nuevo = antes + cuantos
    h.setdefault("dias", {})[hoy] = nuevo
    _guardar_json(HABITOS_PATH, datos)
    _aviso("✓ Registrado")
    try:
        record_stat("habitos")
    except Exception:
        pass
    _registrar_undo(f"registro de «{h['nombre']}»", lambda: _retroceder_habito(clave))
    meta = h["meta"]
    racha = _racha_habito(h)
    if antes < meta <= nuevo:
        _aviso(f"🎉 ¡Meta cumplida!")
        estado.set_emocion("celebrar", 6.0)
        return (f"¡Meta cumplida para «{h['nombre']}»: {nuevo} de {meta}! "
                f"Racha de {racha} día" + ("s." if racha != 1 else "."))
    return f"«{h['nombre']}»: {nuevo} de {meta} hoy. Racha de {racha} día" + ("s." if racha != 1 else ".")


def _retroceder_habito(clave):
    datos = _habitologia()
    h = datos.get(clave)
    if h:
        hoy = str(datetime.date.today())
        nuevo = max(0, h.get("dias", {}).get(hoy, 0) - 1)
        if nuevo:
            h["dias"][hoy] = nuevo
        else:
            h["dias"].pop(hoy, None)
        _guardar_json(HABITOS_PATH, datos)
    _aviso("Deshago ✓")


def uncheck_habit(name):
    """Quita UN registro del hábito de hoy (missclick / error)."""
    datos, clave = _habito_por_nombre(name)
    if clave is None:
        return "No conozco ese hábito."
    h = datos[clave]
    hoy = str(datetime.date.today())
    antes = h.get("dias", {}).get(hoy, 0)
    if antes <= 0:
        return f"«{h['nombre']}» hoy no tiene registros que quitar."
    _retroceder_habito(clave)
    return (f"Quité un registro de «{h['nombre']}»: "
            f"{max(0, antes - 1)} de {h['meta']} hoy.")


def delete_habit(name):
    """BORRA un hábito de la lista (undo lo revive con racha y todo)."""
    datos, clave = _habito_por_nombre(name)
    if clave is None:
        habitos = ", ".join(h["nombre"] for h in datos.values()) or "ninguno aún"
        return f"No tengo ese hábito. Tienes: {habitos}."
    borrado = datos.pop(clave)
    _guardar_json(HABITOS_PATH, datos)
    _registrar_undo(f"borrado de «{borrado['nombre']}»",
                    lambda: _revivir_habito(clave, borrado))
    _aviso("🗑 Hábito borrado")
    return (f"Hábito «{borrado['nombre']}» borrado. "
            f"Di «deshaz eso» si te arrepientes.")


def _revivir_habito(clave, h):
    datos = _habitologia()
    datos[clave] = h
    _guardar_json(HABITOS_PATH, datos)
    _aviso("Deshago ✓")


def habit_status():
    datos = _habitologia()
    if not datos:
        return "Todavía no tienes hábitos. Di «crea el hábito agua con meta 8»."
    hoy = str(datetime.date.today())
    lineas = []
    cumplidos = 0
    for h in datos.values():
        hecho = h.get("dias", {}).get(hoy, 0)
        if hecho >= h["meta"]:
            cumplidos += 1
        racha = _racha_habito(h)
        emoji = "✅" if hecho >= h["meta"] else "⏳"
        lineas.append(f"  {emoji} {h['nombre']}: {hecho} de {h['meta']} "
                      f"(racha de {racha})")
    return (f"Hoy: {cumplidos} de {len(datos)} hábitos cumplidos.\n"
            + "\n".join(lineas))


def resumen_dia():
    """Frase corta para el parte del mañana y para la GUI."""
    try:
        datos = _leer_json(TAREAS_PATH, {"pendientes": []})
        n_pend = len(datos.get("pendientes", []))
    except Exception:
        n_pend = 0
    try:
        habitos = _habitologia()
        hoy = str(datetime.date.today())
        cumplidos = sum(1 for h in habitos.values()
                        if h.get("dias", {}).get(hoy, 0) >= h.get("meta", 1))
        n_hab = len(habitos)
    except Exception:
        cumplidos, n_hab = 0, 0
    partes = []
    if n_pend:
        partes.append(f"{n_pend} tarea" + ("s" if n_pend != 1 else "") + " pendiente" + ("s" if n_pend != 1 else ""))
    if n_hab:
        partes.append(f"{cumplidos} de {n_hab} hábitos cumplidos hoy")
    return ". ".join(partes) + "." if partes else "Día limpio: sin tareas ni hábitos pendientes."


# ── Enfoque / temporizador ──────────────────────────────────────────
def focus(minutes):
    """Bloque de enfoque (o temporizador): cuenta atrás visible en la isla."""
    try:
        minutos = max(1, min(180, int(float(minutes))))
    except (TypeError, ValueError):
        minutos = 25
    cancelar = threading.Event()
    if _FOCO["cancelar"] is not None:
        _FOCO["cancelar"].set()       # reemplaza el temporizador anterior
    _FOCO["cancelar"] = cancelar
    _FOCO["total"] = minutos * 60          # el anillo del panel lo usa
    try:
        record_stat("foco_min", minutos)
    except Exception:
        pass
    threading.Thread(target=_correr_foco, args=(minutos, cancelar),
                     daemon=True).start()
    _registrar_undo(f"enfoque de {minutos} min",
                    lambda: stop_timer() if _FOCO["cancelar"] is cancelar else None)
    return (f"Bloque de enfoque de {minutos} minutos iniciado. La cuenta "
            "va en la isla. ¡A darle, señor!")


def _correr_foco(minutos, cancelar, tick=1.0):
    """Cuenta atrás; `tick` es el paso real en segundos (1.0 en producción;
    más corto solo para pruebas)."""
    restante = int(round(minutos * 60 / tick))
    while restante > 0:
        if cancelar.wait(tick):
            return
        restante -= 1
        total = int(round(restante * tick))
        mm, ss = divmod(total, 60)
        estado.set_crono(f"{mm:02d}:{ss:02d}")
    estado.set_crono("")
    estado.set_aviso("🎉 ¡Enfoque completado!")
    estado.set_emocion("celebrar", 6.0)
    try:
        import tts
        if _WINDOWS:
            for _ in range(3):
                winsound.Beep(880, 250)
                time.sleep(0.12)
        tts.speak(f"Bloque de enfoque de {minutos} minutos terminado. "
                  "¡Buen trabajo, Dante!")
    except Exception:
        pass


def stop_timer():
    """Cancela el temporizador de enfoque activo."""
    cancelar = _FOCO["cancelar"]
    if cancelar is None or cancelar.is_set():
        return "No hay ningún temporizador activo, señor."
    cancelar.set()
    estado.set_crono("")
    return "Temporizador cancelado."


_RECUERDOS = {}   # clave -> threading.Event de cancelación


def remind_every(minutes, message):
    """Recordatorio recurrente: avisa en voz cada N minutos hasta cancelarlo
    («recuérdame beber agua cada 30 minutos», «cada hora párate a estirar»)."""
    try:
        minutos = max(1, min(24 * 60, int(float(minutes))))
    except (TypeError, ValueError):
        return "Dime cada cuántos minutos, señor."
    message = str(message or "").strip() or "Recordatorio"
    cancelar = threading.Event()
    clave = f"{minutos}:{message[:40]}"
    if clave in _RECUERDOS:
        _RECUERDOS[clave].set()          # reemplaza al anterior igual
    _RECUERDOS[clave] = cancelar

    def _loop():
        while not cancelar.wait(minutos * 60):
            estado.set_aviso(f"⏰ {message}")
            if not _DND["on"]:              # en No Molestar: solo visual
                try:
                    if _WINDOWS:
                        winsound.Beep(880, 300)
                    _avisar_suave(f"Recordatorio: {message}")
                except Exception:
                    pass

    threading.Thread(target=_loop, daemon=True).start()
    _registrar_undo(f"recordatorio cada {minutos} min «{message}»",
                    lambda: (_RECUERDOS.pop(clave, None), cancelar.set()))
    return (f"Listo, señor: te recordaré «{message}» cada {minutos} minutos. "
            "Di «para los recordatorios» para callarlos.")


def stop_reminders():
    """Cancela TODOS los recordatorios recurrentes activos."""
    n = len(_RECUERDOS)
    for ev in list(_RECUERDOS.values()):
        ev.set()
    _RECUERDOS.clear()
    if n:
        return f"Listo: {n} recordatorio(s) recurrente(s) cancelados."
    return "No había recordatorios recurrentes activos, señor."


def list_reminders():
    """«Qué recordatorios tengo»: lista los recurrentes activos."""
    if not _RECUERDOS:
        return "No hay recordatorios recurrentes activos, señor."
    partes = []
    for clave in _RECUERDOS:
        try:
            m, msg = clave.split(":", 1)
            partes.append(f"cada {int(float(m))} min: «{msg}»")
        except Exception:
            partes.append(clave)
    return "Recordatorios activos: " + "; ".join(partes) + "."


def clipboard_clear():
    """Vacía el historial del portapapeles de NEXUS («borra mi historial
    de copiados»). El portapapeles actual de Windows no se toca."""
    _guardar_json(CLIP_PATH, [])
    return "Historial del portapapeles vaciado, señor."


def decir(texto):
    """Lee un texto en voz alta (leer el portapapeles, un mensaje del chat,
    anunciar algo al usuario)."""
    texto = str(texto or "").strip()
    if not texto:
        return "No hay nada que leer, señor."
    import tts
    tts.speak(tts.plano(texto[:800]))
    return "Leyendo en voz alta, señor."


def system_power(action, minutes=0):
    """Energía del PC: apagar / reiniciar / suspender / bloquear, con retardo
    opcional en minutos. El apagado/reinicio programado se puede cancelar con
    «cancela el apagado» (shutdown /a)."""
    a = (action or "").lower().strip()
    aliases = {"apagar": "apagar", "shutdown": "apagar", "off": "apagar",
               "reiniciar": "reiniciar", "restart": "reiniciar", "reboot": "reiniciar",
               "suspender": "suspender", "dormir": "suspender", "sleep": "suspender",
               "hibernar": "suspender",
               "bloquear": "bloquear", "lock": "bloquear", "bloquear pantalla": "bloquear",
               "cancelar": "cancelar", "cancela el apagado": "cancelar",
               "cancelar apagado": "cancelar"}
    a = aliases.get(a, a)
    try:
        minutos = max(0, min(24 * 60, int(float(minutes or 0))))
    except (TypeError, ValueError):
        minutos = 0
    if a == "cancelar":
        subprocess.run(["shutdown", "/a"], capture_output=True)
        return "Apagado o reinicio programado cancelado, señor."
    if a not in ("apagar", "reiniciar", "suspender", "bloquear"):
        return ("Acción de energía desconocida. Usa: apagar, reiniciar, "
                "suspender o bloquear.")
    if a == "bloquear":
        subprocess.run(["rundll32", "user32.dll,LockWorkStation"],
                       capture_output=True)
        return "PC bloqueado, señor. ¡Hasta pronto!"
    if a == "suspender":
        def _susp():
            subprocess.run(["rundll32", "powrprof.dll,SetSuspendState", "0,1,0"],
                           capture_output=True)
        if minutos:
            threading.Timer(minutos * 60, _susp).start()
            return f"Suspenderé el PC en {minutos} minutos, señor."
        _susp()
        return "Suspendiendo el PC ahora, señor. ¡Hasta luego!"
    flag = "/s" if a == "apagar" else "/r"
    subprocess.run(["shutdown", flag, "/t", str(minutos * 60)],
                   capture_output=True)
    _registrar_undo(f"{a} del PC (en {minutos} min)",
                    lambda: subprocess.run(["shutdown", "/a"],
                                            capture_output=True))
    if minutos:
        return (f"El PC se {a}rá en {minutos} minutos. Di «cancela el apagado» "
                "para anularlo, señor.")
    return f"{'Apagando' if a == 'apagar' else 'Reiniciando'} el PC ahora, señor. ¡Hasta pronto!"


# ═══════════════════════ Correo: GMail con contraseña de aplicación ═══════════════════════

BORRADOR_CORREO = None   # el panel lo mira: dict(body=..., subject=..., to=...)


def _email_cfg():
    """(usuario, contraseña de aplicación) desde config; vacío si no hay."""
    import config
    return ((getattr(config, "EMAIL_USER", "") or "").strip(),
            (getattr(config, "EMAIL_APP_PASS", "") or "").strip())


def draft_email(body, subject="", to=""):
    """Prepara el correo DICTADO y pide al panel abrir el diálogo.

    La dirección NO se dicta (whisper la escucha mal): se escribe en el
    diálogo, donde además se puede editar todo antes de enviar.
    """
    global BORRADOR_CORREO
    dato = (body or "").strip()
    if not dato:
        return "¿Qué quieres que diga el correo?"
    BORRADOR_CORREO = {"body": dato,
                       "subject": (subject or "").strip(),
                       "to": (to or "").strip()}
    _aviso("📧 Borrador listo")
    return ("BORRADOR listo: se abrió un diálogo para que pongas la "
            "dirección, edites el mensaje y lo envíes.")


def send_email(to, subject, body):
    """Envía el correo con el GMail de Dante (SMTP + contraseña de app)."""
    usuario, clave = _email_cfg()
    if not usuario or not clave:
        return ("Falta configurar el correo: en config.py pon EMAIL_USER "
                "y EMAIL_APP_PASS (la contraseña de aplicación de Google; "
                "activa la verificación en 2 pasos primero). Mira el README.")
    destino = (to or "").strip()
    if "@" not in destino:
        return f"«{destino}» no parece una dirección de correo válida."
    import smtplib
    from email.header import Header
    from email.mime.text import MIMEText
    msg = MIMEText(body or "", "plain", "utf-8")
    msg["Subject"] = Header(subject or "(sin asunto)", "utf-8")
    msg["From"] = usuario
    msg["To"] = destino
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as srv:
            srv.login(usuario, clave)
            srv.sendmail(usuario, [destino], msg.as_string())
    except Exception as exc:
        return (f"No pude enviar el correo: {type(exc).__name__}: {exc}. "
                "Revisa EMAIL_USER y EMAIL_APP_PASS en config.py.")
    _aviso("📧 Enviado")
    return f"Correo enviado a {destino}."


# ═══════════════════════ GitHub: commit + push (estilo GitHub Desktop) ═══════════════════════

_NO_VENTANA = 0x08000000 if os.name == "nt" else 0   # no abrir consolas negras


def _git_exe():
    """git del PATH o el que trae GitHub Desktop adentro."""
    cual = shutil.which("git")
    if cual:
        return cual
    patron = os.path.expandvars(
        r"%LOCALAPPDATA%\GitHubDesktop\app-*\resources\app\git\cmd\git.exe")
    hallados = sorted(__import__("glob").glob(patron))
    return hallados[-1] if hallados else None


def _git(carpeta, *args):
    """Corre un git -C carpeta <args>; devuelve stdout o lanza error claro."""
    exe = _git_exe()
    if exe is None:
        raise FileNotFoundError(
            "no encontré git (ni el que viene con GitHub Desktop)")
    kwargs = {"capture_output": True, "text": True, "encoding": "utf-8",
              "errors": "replace", "timeout": 90}
    if os.name == "nt":
        kwargs["creationflags"] = _NO_VENTANA
    r = subprocess.run([exe, "-C", str(carpeta), *args], **kwargs)
    if r.returncode != 0:
        lineas = (r.stderr or r.stdout or "").strip().splitlines()
        raise RuntimeError(lineas[-1] if lineas else f"git {args[0]} falló")
    return (r.stdout or "").strip()


def github_push(folder, repo="", message=""):
    """Commit de TODOS los cambios de una carpeta + push al repo.

    GitHub Desktop deja las credenciales guardadas en Windows: el push
    sale solo, sin pedir claves.
    """
    bruto = (folder or "").strip().strip('"')
    carpeta = Path(FOLDER_ALIASES.get(bruto.lower(), bruto))
    if not carpeta.exists():
        return (f"No encontré la carpeta «{folder}». Pásame la ruta "
                "completa del proyecto.")
    try:
        _git(carpeta, "rev-parse", "--is-inside-work-tree")
    except (FileNotFoundError, RuntimeError) as exc:
        return (f"«{folder}» no es un repo de git (o {exc}). Ábrela una "
                "vez en GitHub Desktop y vuelve a intentarlo.")
    cambios = _git(carpeta, "status", "--porcelain")
    if not cambios:
        return f"En «{carpeta.name}» no hay cambios que subir, señor."
    n = len([l for l in cambios.splitlines() if l.strip()])
    _git(carpeta, "add", "-A")
    commit = (message or "").strip() or ("cambios del "
                                        + datetime.date.today().isoformat())
    _git(carpeta, "commit", "-m", commit)
    remotos = _git(carpeta, "remote").split()
    destino = ""
    if remotos:
        if repo:
            clave = repo.strip().lower().strip("/")
            for r in remotos:
                if clave in _git(carpeta, "remote", "get-url", r).lower():
                    destino = r
                    break
        if not destino:
            destino = ("origin" if "origin" in remotos else remotos[0])
    if not destino:
        return (f"Hice el commit en «{carpeta.name}», pero la carpeta no "
                "tiene remotos: ábrela en GitHub Desktop, publícala y "
                "pídeme el push otra vez.")
    rama = _git(carpeta, "rev-parse", "--abbrev-ref", "HEAD") or "main"
    _git(carpeta, "push", destino, "HEAD")
    _aviso("🚀 Push listo")
    return (f"Commit «{commit}» con {n} archivos y push de la rama "
            f"«{rama}» a {destino}. Enhorabuena, señor.")


# ═══════════ VENTANAS: listar, traer al frente, minimizar todo ═══════
def list_windows():
    """Ventanas abiertas con título (para «ponme Chrome delante»)."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(256)
            if u.GetWindowTextW(h, buf, 256) and buf.value.strip():
                pid = wintypes.DWORD()
                u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                app = ""
                try:
                    ph = k.OpenProcess(0x0410, False, pid.value)  # QUERY|VM_READ
                    if ph:
                        b = ctypes.create_unicode_buffer(256)
                        sz = wintypes.DWORD(256)
                        if k.QueryFullProcessImageNameW(ph, 0, b, ctypes.byref(sz)):
                            app = Path(b.value).name
                        k.CloseHandle(ph)
                except Exception:
                    pass
                out.append({"titulo": buf.value.strip(), "app": app})
        return True

    u.EnumWindows(cb, 0)
    vistos = set()
    res = []
    for w in out:
        if w["titulo"] not in vistos:
            vistos.add(w["titulo"])
            res.append(w)
    return res[:40]


def _hwnd_de_titulo(titulo):
    """HWND de la primera ventana visible cuyo título contenga «titulo».
    Nunca toca las ventanas de NEXUS (mismo PID) para no autocerrarnos."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    t = (titulo or "").strip().lower()
    if not t:
        return None, ""
    mio = os.getpid()
    objetivo = [None, ""]

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        buf = ctypes.create_unicode_buffer(256)
        if u.IsWindowVisible(h) and u.GetWindowTextW(h, buf, 256) \
                and t in buf.value.lower():
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value == mio:      # es nuestra: la ignoramos
                return True
            objetivo[0] = h
            objetivo[1] = buf.value.strip()
            return False
        return True

    u.EnumWindows(cb, 0)
    return objetivo[0], objetivo[1]


def focus_window(titulo):
    """Pone al frente la ventana cuyo título contenga «titulo»."""
    import ctypes
    u = ctypes.windll.user32
    h, nombre = _hwnd_de_titulo(titulo)
    if not h:
        return f"No encontré ninguna ventana con «{titulo}»."
    u.ShowWindow(h, 9)          # SW_RESTORE
    u.SetForegroundWindow(h)
    return f"Listo, señor: «{nombre}» está delante."


def _accion_ventana(titulo, comando, accion):
    """Aplica ShowWindow/PostMessage a la ventana encontrada."""
    import ctypes
    u = ctypes.windll.user32
    h, nombre = _hwnd_de_titulo(titulo)
    if not h:
        return f"No encontré ninguna ventana con «{titulo}»."
    if comando == "cerrar":
        u.PostMessageW(h, 0x0010, 0, 0)      # WM_CLOSE
        return f"Ventana «{nombre}» cerrada, señor."
    u.ShowWindow(h, comando)
    return f"{accion} «{nombre}»."


def minimize_window(titulo):
    """Minimiza una ventana concreta por su título («minimiza Chrome»)."""
    return _accion_ventana(titulo, 6, "Minimizada")      # SW_MINIMIZE


def maximize_window(titulo):
    """Maximiza una ventana concreta («maximiza VS Code»)."""
    return _accion_ventana(titulo, 3, "Maximizada")      # SW_MAXIMIZE


def restore_window(titulo):
    """Restaura el tamaño de una ventana («restaura Spotify»)."""
    return _accion_ventana(titulo, 9, "Restaurada")      # SW_RESTORE


def close_window(titulo):
    """Cierra una ventana concreta («cierra Chrome») con WM_CLOSE."""
    return _accion_ventana(titulo, "cerrar", "Cerrada")


def get_volume():
    """Volumen actual del sistema en porcentaje (solo con pycaw)."""
    if not _PYCAW:
        return "No tengo lectura fina del volumen (instala pycaw)."
    try:
        import comtypes
        comtypes.CoInitialize()
        devices = AudioUtilities.GetSpeakers()
        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        volume = interface.QueryInterface(IAudioEndpointVolume)
        return round(volume.GetMasterVolumeLevelScalar() * 100)
    except Exception as exc:
        return f"No pude leer el volumen: {exc}"


def minimize_all():
    """Minimiza todas las ventanas (equivalente a Win+M)."""
    import ctypes
    u = ctypes.windll.user32
    shell = u.GetShellWindow()
    u.SendMessageW(shell, 0x0111, 419, 0)   # WM_COMMAND / SC_MINIMIZEALL
    return "Todas las ventanas minimizadas."


# ═══════════ MODO FOCO: volumen bajo + música pausada ═══════════════
FOCO_PATH = Path.home() / "nexus_foco.json"


def modo_foco(on):
    """Modo concentración: baja el volumen y pausa lo que suena."""
    on = bool(on)
    if on:
        try:
            set_volume(15)
        except Exception:
            pass
        try:
            music_control("pause")
        except Exception:
            pass
    else:
        try:
            set_volume(60)
        except Exception:
            pass
    _guardar_json(FOCO_PATH, {"on": on, "ts": time.time()})
    return ("Modo foco ACTIVADO: volumen al 15 por ciento y música pausada."
            if on else "Modo foco desactivado: volumen al 60 por ciento.")


# ═══════════ NOTAS / DIARIO ═════════════════════════════════════════
NOTAS_PATH = Path.home() / "nexus_notas.json"


def add_note(texto):
    """Anota algo en el diario con fecha y hora."""
    t = (texto or "").strip()
    if not t:
        return "¿Qué anoto, señor?"
    notas = _leer_json(NOTAS_PATH, [])
    if not isinstance(notas, list):
        notas = []
    entrada = {"ts": datetime.datetime.now().isoformat(timespec="seconds"),
               "texto": t}
    notas.append(entrada)
    _guardar_json(NOTAS_PATH, notas[-200:])     # tope de 200 notas
    try:
        record_stat("notas")
    except Exception:
        pass
    return f"Anotado: «{t}»."


def list_notes(n=30):
    notas = _leer_json(NOTAS_PATH, [])
    if not isinstance(notas, list):
        return []
    notas = list(reversed(notas))
    # las ancladas (pin) primero; estable: dentro de cada grupo, la más reciente
    notas = sorted(notas, key=lambda x: not bool(x.get("pin")))
    return notas[:n]


def search_notes(q):
    q = (q or "").lower()
    return [n for n in list_notes(200) if q in (n.get("texto") or "").lower()]


def pin_note(texto):
    """Ancla / desancla una nota (que quede arriba de la lista):
    «ancla la nota X», «fija la nota de X», «desanclá»."""
    t = (texto or "").strip().lower()
    if not t:
        return "¿Qué nota anclo, señor?"
    notas = _leer_json(NOTAS_PATH, [])
    if not isinstance(notas, list):
        return "No hay notas todavía."
    for n in reversed(notas):
        if isinstance(n, dict) and t in (n.get("texto") or "").lower():
            nuevo = not bool(n.get("pin"))
            n["pin"] = nuevo
            _guardar_json(NOTAS_PATH, notas)
            return (f"Nota anclada arriba: «{n['texto'][:60]}»."
                    if nuevo else
                    f"Nota desanclada: «{n['texto'][:60]}».")
    return f"No encontré ninguna nota con «{texto}», señor."


# ═══════════ MODO NO MOLESTAR (DND): avisos visuales + volumen bajo ════
_DND_PATH = Path.home() / "nexus_dnd.json"
_DND = {"on": False, "vol_antes": None}


def _cargar_dnd():
    """Al arrancar, recupera el modo no molestar guardado (para que un
    reinicio no deje los avisos sonando si estabas en silencio)."""
    try:
        d = _leer_json(_DND_PATH, {})
        _DND["on"] = bool(d.get("on"))
        v = d.get("vol_antes")
        _DND["vol_antes"] = int(v) if isinstance(v, (int, float)) else None
    except Exception:
        pass


_cargar_dnd()


def _volumen_scalar():
    """(lee, escribe) el volumen maestro como scalar 0..1 vía pycaw, o
    None si no hay pycaw."""
    if not _PYCAW:
        return None
    import comtypes
    comtypes.CoInitialize()
    devices = AudioUtilities.GetSpeakers()
    interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    volume = interface.QueryInterface(IAudioEndpointVolume)
    return (lambda: volume.GetMasterVolumeLevelScalar(),
            lambda x: volume.SetMasterVolumeLevelScalar(max(0.0, min(1.0, x)), None))


def modo_dnd(on):
    """«Modo no molestar»: los recordatorios y avisos automáticos dejan
    de sonar en voz (siguen en pantalla) y el volumen baja al 15%;
    al salir, se restaura el volumen anterior. Las órdenes explícitas
    («léeme…», «dime…») SÍ hablan."""
    on = bool(on)
    antes = _DND["on"]
    if on == antes:
        return ("El modo no molestar ya estaba así, señor."
                if on else "El modo no molestar ya estaba apagado, señor.")
    _DND["on"] = on
    _guardar_json(_DND_PATH, {"on": on, "vol_antes": _DND["vol_antes"]})
    _registrar_undo(f"modo no molestar {'ON' if on else 'OFF'}",
                    lambda: modo_dnd(antes))
    detalle = ""
    try:
        vol = _volumen_scalar()
        if vol:
            lee, escribe = vol
            if on:
                actual = round(lee() * 100)
                if _DND["vol_antes"] is None:
                    _DND["vol_antes"] = actual
                    _guardar_json(_DND_PATH, {"on": on, "vol_antes": actual})
                escribe(0.15)
                detalle = f" Volumen bajado del {actual}% al 15%."
            else:
                if _DND["vol_antes"] is not None:
                    escribe(_DND["vol_antes"] / 100.0)
                    detalle = f" Volumen restaurado al {_DND['vol_antes']}%."
                    _DND["vol_antes"] = None
                    _guardar_json(_DND_PATH, {"on": False, "vol_antes": None})
    except Exception:
        pass
    estado.set_aviso("🔕 No molestar: ON (avisos en silencio)" if on
                     else "🔔 No molestar: OFF")
    return (("Modo no molestar activado, señor: los recordatorios seguirán "
             "en pantalla pero en silencio." if on else
             "Modo no molestar desactivado, señor.") + detalle)


def _avisar_suave(texto):
    """Habla un aviso SOLO si el modo no molestar está OFF."""
    if _DND["on"]:
        return
    try:
        import tts
        tts.speak(texto)
    except Exception:
        pass


# ═══════════ INFO DEL SISTEMA (uptime, disco, batería, CPU, RAM) ════
def system_info():
    """«Cómo está mi PC», «espacio en disco», «batería», «cuánto llevo
    prendido»: estado real del equipo vía psutil."""
    import datetime as _dt
    out = {}
    try:
        boot = _dt.datetime.fromtimestamp(psutil.boot_time())
        uso = _dt.datetime.now() - boot
        d, resto = uso.days, uso.seconds
        h, resto = divmod(resto, 3600)
        m = resto // 60
        out["uptime"] = f"{d}d {h}h {m}m" if d else f"{h}h {m}m"
    except Exception:
        out["uptime"] = "?"
    try:
        du = psutil.disk_usage("C:\\")
        out["disco_libre_gb"] = round(du.free / (1024 ** 3), 1)
        out["disco_total_gb"] = round(du.total / (1024 ** 3), 1)
    except Exception:
        out["disco_libre_gb"] = None
    try:
        bat = psutil.sensors_battery()
        out["bateria_pct"] = round(bat.percent) if bat else None
        out["bateria_cargando"] = bool(bat.is_plugged) if bat else None
    except Exception:
        out["bateria_pct"] = None
    try:
        out["cpu_pct"] = round(psutil.cpu_percent(interval=0.2), 1)
        out["ram_pct"] = round(psutil.virtual_memory().percent, 1)
    except Exception:
        pass
    return out


# ═══════════ RUTINAS automatizadas (un paso por línea) ══════════════
RUTINAS_PATH = Path.home() / "nexus_rutinas.json"

_RUTINAS_FABRICA = {
    "mañana": ["decir Buenos días, señor. Qué gusto verlo.",
               "abrir chrome",
               "buscar noticias de hoy en Colombia"],
    "trabajo": ["foco on", "abrir vscode", "volumen 30",
                "decir Modo trabajo: enfoque activado y VS Code al frente."],
    "noche": ["volumen 25", "musica pause",
              "decir Buenas noches, señor. Que descanse."],
}


def list_routines():
    r = dict(_RUTINAS_FABRICA)
    r.update(_leer_json(RUTINAS_PATH, {}))
    return r


def guardar_rutina(nombre, texto):
    nombre = (nombre or "").strip().lower()
    if not nombre:
        return "Ponle nombre a la rutina."
    pasos = [l.strip() for l in (texto or "").splitlines()
             if l.strip() and not l.strip().startswith("#")]
    if not pasos:
        return "La rutina quedó vacía."
    rutinas = _leer_json(RUTINAS_PATH, {})
    rutinas[nombre] = pasos
    _guardar_json(RUTINAS_PATH, rutinas)
    return f"Rutina «{nombre}» guardada con {len(pasos)} pasos."


def borrar_rutina(nombre):
    rutinas = _leer_json(RUTINAS_PATH, {})
    if (nombre or "").lower() in rutinas:
        del rutinas[nombre.lower()]
        _guardar_json(RUTINAS_PATH, rutinas)
        return f"Rutina «{nombre}» eliminada."
    return f"No existe la rutina «{nombre}»."


def duplicar_rutina(nombre):
    """Copia una rutina guardada con otro nombre («duplica la rutina
    trabajo») para editar la copia sin tocar la original."""
    nombre = (nombre or "").strip().lower()
    todas = list_routines()
    if nombre not in todas:
        return f"No existe la rutina «{nombre}»."
    rutinas = _leer_json(RUTINAS_PATH, {})
    base = f"{nombre}_copia"
    nuevo = base
    i = 2
    while nuevo in todas:
        nuevo = f"{base}{i}"
        i += 1
    rutinas[nuevo] = list(todas[nombre])
    _guardar_json(RUTINAS_PATH, rutinas)
    return f"Rutina «{nombre}» duplicada como «{nuevo}» ({len(rutinas[nuevo])} pasos)."


def _ejecutar_paso(p):
    """Un paso de rutina: «decir …», «abrir …», «web …», «buscar …»,
    «volumen N», «musica X», «nota …», «ventana …», «foco on/off», «esperar N»."""
    pl = p.strip().lower()
    try:
        if pl.startswith("decir "):
            import tts
            tts.speak(p[6:])
            return f"dicho: {p[6:]}"
        if pl.startswith("abrir "):
            return str(open_app(p[6:]))
        if pl.startswith("web "):
            return str(open_website(p[4:]))
        if pl.startswith("buscar "):
            return str(search_online(p[7:]))[:120]
        if pl.startswith("volumen "):
            return str(set_volume(int(pl.split()[1])))
        if pl.startswith("musica "):
            return str(music_control(pl.split(None, 1)[1]))[:120]
        if pl.startswith("nota "):
            return str(add_note(p[5:]))
        if pl.startswith("ventana "):
            return str(focus_window(p[8:]))
        if pl in ("foco on", "foco off"):
            return str(modo_foco(pl == "foco on"))
        if pl.startswith("esperar "):
            time.sleep(min(60, float(pl.split()[1])))
            return f"esperé {pl.split()[1]} s"
        if pl == "minimizar":
            return str(minimize_all())
        if pl.startswith("tarea "):
            return str(add_task(p[6:]))
        return f"paso desconocido: «{p}»"
    except Exception as exc:
        return f"falló «{p}»: {type(exc).__name__}: {exc}"


def run_routine(nombre, dry=False):
    """Ejecuta una rutina paso a paso. dry=True solo la lista (pruebas)."""
    nombre = (nombre or "").strip().lower()
    rutinas = list_routines()
    pasos = rutinas.get(nombre)
    if pasos is None:
        return (f"No tengo una rutina «{nombre}». "
                f"Disponibles: {', '.join(sorted(rutinas)) or 'ninguna'}.")
    if dry:
        return "DRY RUN «%s» (%d pasos):\n" % (nombre, len(pasos)) + "\n".join(
            f"  {i+1}. {p}" for i, p in enumerate(pasos))
    resultados = []
    for p in pasos:
        resultados.append(_ejecutar_paso(p))
        time.sleep(0.25)
    return f"Rutina «{nombre}» terminada ({len(pasos)} pasos)."


# ═══════════ PORTAPAPELES con historial ═════════════════════════════
CLIP_PATH = Path.home() / "nexus_clipboard.json"


def _clip_api():
    """user32/kernel32 con argtypes bien puestos (en 64-bit, sin ellos
    los HANDLE se truncan a 32 bits y GlobalLock revienta)."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    u.OpenClipboard.argtypes = [wintypes.HWND]
    u.OpenClipboard.restype = wintypes.BOOL
    u.GetClipboardData.argtypes = [wintypes.UINT]
    u.GetClipboardData.restype = wintypes.HANDLE
    u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u.SetClipboardData.restype = wintypes.HANDLE
    u.EmptyClipboard.restype = wintypes.BOOL
    u.CloseClipboard.restype = wintypes.BOOL
    k.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k.GlobalLock.restype = wintypes.LPVOID
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k.GlobalUnlock.restype = wintypes.BOOL
    k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k.GlobalAlloc.restype = wintypes.HGLOBAL
    return u, k


def get_clipboard():
    """Lee el portapapeles (texto) sin modificarlo."""
    import ctypes
    u, k = _clip_api()
    if not u.OpenClipboard(0):
        return ""
    try:
        h = u.GetClipboardData(13)          # CF_UNICODETEXT
        if not h:
            return ""
        ptr = k.GlobalLock(h)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def set_clipboard(texto):
    """Pone texto al portapapeles."""
    import ctypes
    u, k = _clip_api()
    if not u.OpenClipboard(0):
        return False
    try:
        u.EmptyClipboard()
        if not str(texto):
            return True                            # clipboard vacío
        data = (str(texto) + "\0").encode("utf-16-le")
        h = k.GlobalAlloc(0x0002, len(data))      # GMEM_MOVEABLE
        if not h:
            return False
        ptr = k.GlobalLock(h)
        if not ptr:
            return False
        ctypes.memmove(ptr, data, len(data))
        k.GlobalUnlock(h)
        u.SetClipboardData(13, h)
        return True
    finally:
        u.CloseClipboard()


def clip_save(texto):
    """Guarda el portapapeles en el historial (máx 20, sin repetir seguidas)."""
    t = (texto or "").strip()
    if not t:
        return
    hist = _leer_json(CLIP_PATH, [])
    if not isinstance(hist, list):
        hist = []
    if hist and hist[0] == t:
        return
    hist.insert(0, t)
    _guardar_json(CLIP_PATH, hist[:20])


def clipboard_history(n=20):
    hist = _leer_json(CLIP_PATH, [])
    return hist[:n] if isinstance(hist, list) else []


# ═══════════ ESTADÍSTICAS de uso (para la tarjeta «Tu día») ═════════
STATS_PATH = Path.home() / "nexus_stats.json"


def record_stat(evento, n=1):
    """Suma 1 (o n) al contador de hoy: despertares, tareas, foco_min…"""
    datos = _leer_json(STATS_PATH, {})
    hoy = datetime.date.today().isoformat()
    datos.setdefault(evento, {})
    datos[evento][hoy] = int(datos[evento].get(hoy, 0)) + int(n)
    for ev in datos:   # conserva solo desde el mes actual
        datos[ev] = {k: v for k, v in datos[ev].items() if k >= hoy[:8]}
    _guardar_json(STATS_PATH, datos)
    return datos[evento][hoy]


def get_stats(dias=7):
    """Serie de los últimos N días por evento + totales de hoy."""
    datos = _leer_json(STATS_PATH, {})
    hoy = datetime.date.today()
    dias_lista = [(hoy - datetime.timedelta(days=i)).isoformat()
                  for i in range(dias - 1, -1, -1)]
    eventos = {}
    for ev, por_dia in datos.items():
        eventos[ev] = [int(por_dia.get(d, 0)) for d in dias_lista]
    hoy_d = hoy.isoformat()
    totales = {ev: int((datos.get(ev) or {}).get(hoy_d, 0)) for ev in datos}
    return {"dias": dias_lista, "eventos": eventos, "hoy": totales}


# ═══════════════════════ Esquemas para el LLM ═══════════════════════

TOOLS_JSON = [
    {"type": "function", "function": {
        "name": "get_time", "description": "Hora actual.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_date", "description": "Fecha de hoy: día de la semana, día, mes y año.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_weather", "description": "Clima actual en la ciudad del usuario (temperatura, descripción, humedad, viento). Caché de 10 min.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "weather_data", "description": "Clima actual como datos estructurados (lugar, temp, icono, humedad, viento) para mostrar en pantalla.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "music_info", "description": "Qué suena ahora en el PC (Dopamine, Spotify, Chrome...): título, artista, álbum, portada, estado (playing/paused) y progreso en segundos.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "music_control", "description": "Controla la música que suena en el PC vía SMTC: play, pause, toggle, next (siguiente), prev (anterior), stop.",
        "parameters": {"type": "object",
                       "properties": {"accion": {"type": "string",
                                                 "enum": ["play", "pause", "toggle", "next", "prev", "stop"],
                                                 "description": "Acción sobre la reproducción actual"}},
                       "required": ["accion"]}}},
    {"type": "function", "function": {
        "name": "dopamine_play",
        "description": "PON MÚSICA: abre Dopamine (el reproductor de Dante) y le da play a lo que estaba escuchando antes. Úsala SIEMPRE que Dante diga «pon música», «abre la música», «reproduce música», «quiero escuchar música», «escucho música» — NUNCA abras VLC ni uses play_local_music para eso.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "list_music_sessions", "description": "Diagnóstico: todas las sesiones de música (SMTC) que Windows ve ahora: app, título y estado (playing/paused/stopped). Úsalo para comprobar que el reproductor (Dopamine, Spotify, Chrome…) expone su música.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "list_windows", "description": "Lista las ventanas abiertas ahora con su título (para luego traer una al frente).",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "focus_window", "description": "Pone al frente (trae) la ventana cuyo título contenga el texto dado: «ponme Chrome delante», «trae Spotify».",
        "parameters": {"type": "object",
                       "properties": {"titulo": {"type": "string", "description": "Parte del título de la ventana"}},
                       "required": ["titulo"]}}},
    {"type": "function", "function": {
        "name": "minimize_all", "description": "Minimiza todas las ventanas (como Win+M).",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "minimize_window", "description": "Minimiza SOLO la ventana cuyo título contenga el texto dado («minimiza Chrome», «minimiza la ventana de Spotify»). Nunca minimiza las ventanas de NEXUS.",
        "parameters": {"type": "object",
                       "properties": {"titulo": {"type": "string", "description": "Parte del título de la ventana"}},
                       "required": ["titulo"]}}},
    {"type": "function", "function": {
        "name": "maximize_window", "description": "Maximiza la ventana cuyo título contenga el texto dado («maximiza VS Code»).",
        "parameters": {"type": "object",
                       "properties": {"titulo": {"type": "string"}},
                       "required": ["titulo"]}}},
    {"type": "function", "function": {
        "name": "close_window", "description": "Cierra la ventana cuyo título contenga el texto dado («cierra Chrome», «cierra Spotify»). Envía WM_CLOSE como si cerraras con la X. Nunca cierra las ventanas de NEXUS.",
        "parameters": {"type": "object",
                       "properties": {"titulo": {"type": "string"}},
                       "required": ["titulo"]}}},
    {"type": "function", "function": {
        "name": "get_volume", "description": "A cuánto está el volumen maestro del PC ahora mismo, en porcentaje («qué volumen tengo», «a cuánto está el volumen»).",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "modo_foco", "description": "Modo concentración: baja el volumen del sistema y pausa la música (on=true) o lo restaura (on=false).",
        "parameters": {"type": "object",
                       "properties": {"on": {"type": "boolean"}},
                       "required": ["on"]}}},
    {"type": "function", "function": {
        "name": "modo_dnd",
        "description": "Modo No Molestar (on=true/false): los recordatorios y avisos automáticos dejan de sonar en voz (siguen en pantalla). Las órdenes explícitas sí hablan.",
        "parameters": {"type": "object",
                       "properties": {"on": {"type": "boolean"}},
                       "required": ["on"]}}},
    {"type": "function", "function": {
        "name": "system_info",
        "description": "Estado real del PC: tiempo encendido (uptime), espacio libre en disco, batería, CPU y RAM en porcentaje («cómo está mi PC», «espacio en disco», «cuánto llevo prendido», «batería»).",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "pin_note",
        "description": "Ancla una nota arriba de la lista o la desancla («ancla la nota X», «fija la nota de X», «desanclá»).",
        "parameters": {"type": "object",
                       "properties": {"texto": {"type": "string", "description": "Parte del texto de la nota a anclar/desanclar"}},
                       "required": ["texto"]}}},
    {"type": "function", "function": {
        "name": "add_note", "description": "Anota algo en el diario/notas de Dante con fecha y hora (ej: «anota que…», «qué anoté ayer» → list_notes/search_notes).",
        "parameters": {"type": "object",
                       "properties": {"texto": {"type": "string"}},
                       "required": ["texto"]}}},
    {"type": "function", "function": {
        "name": "list_notes", "description": "Las últimas notas del diario de Dante, de más reciente a más vieja.",
        "parameters": {"type": "object",
                       "properties": {"n": {"type": "integer"}},
                       "required": []}}},
    {"type": "function", "function": {
        "name": "search_notes", "description": "Busca texto en las notas/diario de Dante (ej: «qué anoté sobre el proyecto X»).",
        "parameters": {"type": "object",
                       "properties": {"q": {"type": "string"}},
                       "required": ["q"]}}},
    {"type": "function", "function": {
        "name": "list_routines", "description": "Las rutinas automatizadas disponibles («mañana», «trabajo», «noche»…).",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "run_routine", "description": "Ejecuta una rutina automatizada paso a paso («corre la rutina mañana», «modo trabajo»).",
        "parameters": {"type": "object",
                       "properties": {"nombre": {"type": "string"},
                                      "dry": {"type": "boolean", "description": "Si es true solo lista los pasos sin ejecutarlos"}},
                       "required": ["nombre"]}}},
    {"type": "function", "function": {
        "name": "guardar_rutina", "description": "Crea o reemplaza una rutina: nombre + pasos (uno por línea: decir …, abrir …, web …, buscar …, volumen N, musica play|pause|next|prev, nota …, ventana …, foco on|off, esperar N, minimizar, tarea …).",
        "parameters": {"type": "object",
                       "properties": {"nombre": {"type": "string"},
                                      "texto": {"type": "string", "description": "Pasos, uno por línea"}},
                       "required": ["nombre", "texto"]}}},
    {"type": "function", "function": {
        "name": "borrar_rutina", "description": "Borra una rutina guardada.",
        "parameters": {"type": "object",
                       "properties": {"nombre": {"type": "string"}},
                       "required": ["nombre"]}}},
    {"type": "function", "function": {
        "name": "duplicar_rutina", "description": "Duplica una rutina existente con otro nombre para editar la copia («duplica la rutina trabajo»).",
        "parameters": {"type": "object",
                       "properties": {"nombre": {"type": "string"}},
                       "required": ["nombre"]}}},
    {"type": "function", "function": {
        "name": "get_clipboard", "description": "Lee lo que Dante tiene copiado ahora en el portapapeles.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "clipboard_history", "description": "El historial reciente del portapapeles (lo que se fue copiando).",
        "parameters": {"type": "object",
                       "properties": {"n": {"type": "integer"}},
                       "required": []}}},
    {"type": "function", "function": {
        "name": "set_clipboard", "description": "Pega de nuevo algo del historial: pone el texto en el portapapeles («pégame lo que copié de X»).",
        "parameters": {"type": "object",
                       "properties": {"texto": {"type": "string"}},
                       "required": ["texto"]}}},
    {"type": "function", "function": {
        "name": "get_stats", "description": "Estadísticas de uso de NEXUS de los últimos días (despertares, tareas hechas, minutos de foco, notas…): «¿cómo voy esta semana?».",
        "parameters": {"type": "object",
                       "properties": {"dias": {"type": "integer"}},
                       "required": []}}},
    {"type": "function", "function": {
        "name": "record_stat", "description": "Anota un evento de uso (p. ej. «tarea hecha», «nota creada») para las estadísticas. Uso interno, pero sirve para registrar logros del usuario.",
        "parameters": {"type": "object",
                       "properties": {"evento": {"type": "string"}},
                       "required": ["evento"]}}},
    {"type": "function", "function": {
        "name": "clip_save", "description": "Guarda un texto en el historial del portapapeles de NEXUS (uso interno del vigía).",
        "parameters": {"type": "object",
                       "properties": {"texto": {"type": "string"}},
                       "required": ["texto"]}}},
    {"type": "function", "function": {
        "name": "open_app",
        "description": "Abre una aplicación: chrome, vscode, spotify, discord, whatsapp, calculadora, notepad, paint, word, excel, minecraft, configuración...",
        "parameters": {"type": "object",
                       "properties": {"name": {"type": "string", "description": "Nombre común de la app"}},
                       "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "open_website",
        "description": "Abre una página web por URL (ej: youtube.com).",
        "parameters": {"type": "object",
                       "properties": {"url": {"type": "string"}},
                       "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "search_web",
        "description": "Busca algo en Google y abre los resultados.",
        "parameters": {"type": "object",
                       "properties": {"query": {"type": "string"}},
                       "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "play_youtube",
        "description": "Busca algo en YouTube y abre los resultados (para música o videos).",
        "parameters": {"type": "object",
                       "properties": {"query": {"type": "string"}},
                       "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "system_status",
        "description": "Reporta CPU, RAM, disco y batería del equipo.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "organize_desktop",
        "description": "Organiza los archivos del escritorio en carpetas por tipo (imágenes, documentos, videos, otros).",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "set_reminder",
        "description": "Programa un recordatorio hablado a una hora exacta.",
        "parameters": {"type": "object",
                       "properties": {
                           "message": {"type": "string", "description": "Qué recordar"},
                           "when": {"type": "string", "description": "Fecha y hora: YYYY-MM-DD HH:MM"}},
                       "required": ["message", "when"]}}},
    {"type": "function", "function": {
        "name": "remind_every",
        "description": "Recordatorio recurrente: avisa en voz cada N minutos hasta cancelarlo («recuérdame beber agua cada 30 minutos», «cada hora párate a estirar»).",
        "parameters": {"type": "object",
                       "properties": {
                           "minutes": {"type": "number", "description": "Cada cuántos minutos"},
                           "message": {"type": "string", "description": "Qué recordar"}},
                       "required": ["minutes", "message"]}}},
    {"type": "function", "function": {
        "name": "stop_reminders",
        "description": "Cancela todos los recordatorios recurrentes activos («para los recordatorios», «ya no me recuerdes eso»).",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "list_reminders",
        "description": "Lista los recordatorios recurrentes activos («qué recordatorios tengo», «mis recordatorios»).",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "clipboard_clear",
        "description": "Vacía el historial del portapapeles de NEXUS («borra mi historial de copiados»). No toca el portapapeles actual de Windows.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "decir",
        "description": "Lee un texto en voz alta (leer el portapapeles, leer un mensaje, anunciar algo al usuario).",
        "parameters": {"type": "object",
                       "properties": {
                           "texto": {"type": "string", "description": "El texto a leer en voz alta"}},
                       "required": ["texto"]}}},
    {"type": "function", "function": {
        "name": "system_power",
        "description": "Control de energía del PC: apagar, reiniciar, suspender o bloquear (opcionalmente con retardo en minutos; el apagado/reinicio programado se cancela con «cancela el apagado»).",
        "parameters": {"type": "object",
                       "properties": {
                           "action": {"type": "string", "enum": ["apagar", "reiniciar", "suspender", "bloquear"]},
                           "minutes": {"type": "number", "description": "Retardo opcional en minutos"}},
                       "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "set_volume",
        "description": "Sube o baja el volumen del sistema a un porcentaje (0-100).",
        "parameters": {"type": "object",
                       "properties": {"percent": {"type": "integer"}},
                       "required": ["percent"]}}},
    {"type": "function", "function": {
        "name": "create_note",
        "description": "Guarda una nota de texto con fecha en el archivo de notas de Jarvis.",
        "parameters": {"type": "object",
                       "properties": {"text": {"type": "string"}},
                       "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "open_folder",
        "description": "Abre una carpeta del sistema: escritorio, descargas, documentos, imagenes, videos, musica, canciones — o una ruta completa (ej: C:\\Users\\Dante\\Music\\canciones).",
        "parameters": {"type": "object",
                       "properties": {"name": {"type": "string"}},
                       "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "play_local_music",
        "description": "Reproduce una canción AL AZAR de una carpeta de música LOCAL concreta (por defecto la carpeta 'canciones' dentro de Música). SOLO cuando Dante pida explícitamente esa carpeta o 'una canción de mi disco' — para «pon música» normal usa dopamine_play.",
        "parameters": {"type": "object",
                       "properties": {"folder": {"type": "string",
                                                 "description": "canciones | musica | o una ruta completa"}},
                       "required": []}}},
    {"type": "function", "function": {
        "name": "show_desktop",
        "description": "Minimiza todas las ventanas y muestra el escritorio (como Win+D).",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "search_online",
        "description": "Busca en internet SIN abrir el navegador y devuelve los hallazgos para responder en voz alta. Úsala para datos específicos: specs técnicas, consumo, precios, personas, fechas, actualidad. El usuario sigue usando el PC mientras.",
        "parameters": {"type": "object",
                       "properties": {"query": {"type": "string"}},
                       "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "create_document",
        "description": "Crea un documento Word con un texto, fuente y tamaño de letra, y lo abre. Ej: 'hola muchachos' en Comic Sans tamaño 72.",
        "parameters": {"type": "object",
                       "properties": {"content": {"type": "string", "description": "El texto del documento"},
                                      "font": {"type": "string", "description": "Fuente: Comic Sans, Arial, Calibri..."},
                                      "size": {"type": "integer", "description": "Tamaño de letra en puntos (pt)"},
                                      "filename": {"type": "string", "description": "Nombre o ruta completa, ej: C:\\\\Users\\\\Dante\\\\Desktop\\\\saludo.docx"}},
                       "required": ["content"]}}},
    {"type": "function", "function": {
        "name": "remember",
        "description": "Guarda en la memoria duradera de Jarvis un dato para todas las sesiones futuras. Úsala cuando Dante diga 'recuerda que...', 'aprende...', 'no olvides...' o comparta gustos, datos de sus proyectos o preferencias.",
        "parameters": {"type": "object",
                       "properties": {"text": {"type": "string", "description": "El dato a recordar, en una frase"}},
                       "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "undo",
        "description": "Deshace la última acción reversible (documentos, notas, recuerdos, organización del escritorio, volumen, recordatorios). Úsala cuando Dante diga 'deshaz eso', 'deshazlo', 'cancela lo último' o se arrepienta de algo. Cada llamada deshace UNA acción, la más reciente.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "create_code",
        "description": "Escribe un archivo de código en el Escritorio y lo abre. Úsala cuando Dante pida 'créame/hazme un script/programa/archivo de código' de cualquier lenguaje (python, javascript, html, batch, c...). El contenido va COMPLETO en 'content'.",
        "parameters": {"type": "object",
                       "properties": {"filename": {"type": "string", "description": "Nombre del archivo, ej: 'juego.py'. Sin extensión se añade la del lenguaje"},
                                      "content": {"type": "string", "description": "El código COMPLETO a guardar"},
                                      "language": {"type": "string", "description": "Lenguaje: python, javascript, html, css, batch, java, c, cpp, json, texto"}},
                       "required": ["filename", "content"]}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Lee un archivo de texto de su PC y devuelve su contenido para resumirlo, explicarlo o modificarlo. Úsala cuando Dante diga 'lee X', 'qué hay en X', 'muéstrame X', 'analiza X'. Rutas relativas se buscan en el Escritorio.",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string", "description": "Nombre o ruta del archivo"}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "run_python",
        "description": "Escribe y EJECUTA un script de Python real en su PC y devuelve la salida. Úsala cuando Dante pida 'ejecuta este código', 'prueba esto', 'corre este script' o quiera ver el resultado de un programa.",
        "parameters": {"type": "object",
                       "properties": {"code": {"type": "string", "description": "El código Python COMPLETO a ejecutar"},
                                      "filename": {"type": "string", "description": "Nombre opcional para el script"}},
                       "required": ["code"]}}},
    {"type": "function", "function": {
        "name": "calculate",
        "description": "Calcula una expresión matemática de forma EXACTA (multiplicaciones, potencias, porcentajes, raíces, trigonometría). Úsala SIEMPRE que haya un cálculo concreto, no lo hagas de cabeza.",
        "parameters": {"type": "object",
                       "properties": {"expression": {"type": "string", "description": "La expresión, ej: '17*43', 'sqrt(144)', '(1250-320)*0.19'"}},
                       "required": ["expression"]}}},
    {"type": "function", "function": {
        "name": "list_files",
        "description": "Lista lo que hay en una carpeta de su PC (escritorio, descargas, documentos, música, imágenes, videos, o una ruta completa). Úsala cuando Dante pregunte 'qué hay en X' o quiera explorar carpetas.",
        "parameters": {"type": "object",
                       "properties": {"folder": {"type": "string", "description": "Carpeta: escritorio, descargas, documentos, música, imágenes, videos o ruta completa"}},
                       "required": ["folder"]}}},
    {"type": "function", "function": {
        "name": "look_screen",
        "description": "TUS OJOS: captura la pantalla de Dante ahora mismo y te la manda como imagen para que la veas. Úsala cuando diga «mira», «mira mi pantalla», «mira lo que estoy haciendo», «qué error ves», «qué hay abierto» o quieras ACTUAR según lo que pasa en pantalla. Después de verla, describe lo relevante y ejecuta las herramientas que toquen.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "add_task",
        "description": "Anota una tarea en la lista de pendientes de Dante. Úsala cuando diga «anota una tarea X», «agrégame a la lista X», «tengo que hacer X».",
        "parameters": {"type": "object",
                       "properties": {"text": {"type": "string", "description": "La tarea en pocas palabras"}},
                       "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "complete_task",
        "description": "Marca una tarea como hecha (por número o por nombre aproximado). Úsala cuando diga «ya hice X», «completé X», «tacha X», «terminé X».",
        "parameters": {"type": "object",
                       "properties": {"match": {"type": "string", "description": "Nombre o número de la tarea"}},
                       "required": ["match"]}}},
    {"type": "function", "function": {
        "name": "uncomplete_task",
        "description": "Devuelve una tarea HECHA a pendientes (por si la marcó por error). Úsala cuando diga «la marqué sin querer», «descompleta X», «esa aún no está hecha».",
        "parameters": {"type": "object",
                       "properties": {"match": {"type": "string", "description": "Nombre o número de la tarea hecha"}},
                       "required": ["match"]}}},
    {"type": "function", "function": {
        "name": "delete_task",
        "description": "BORRA una tarea de la lista (pendiente o hecha; se puede deshacer). Úsala cuando diga «borra la tarea X», «elimina X de la lista», «quita X».",
        "parameters": {"type": "object",
                       "properties": {"match": {"type": "string", "description": "Nombre o número de la tarea a borrar"}},
                       "required": ["match"]}}},
    {"type": "function", "function": {
        "name": "list_tasks",
        "description": "Lista las tareas pendientes de Dante. Úsala cuando diga «qué tengo pendiente», «mis tareas», «qué me toca hacer».",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "add_habit",
        "description": "Crea un hábito nuevo con una meta diaria (ej: agua, 8 vasos). Úsala cuando diga «créa el hábito X con meta N».",
        "parameters": {"type": "object",
                       "properties": {"name": {"type": "string", "description": "Nombre del hábito"},
                                      "goal": {"type": "number", "description": "Meta diaria (default 1)"}},
                       "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "check_habit",
        "description": "Registra que Dante cumplió su hábito ahora (cuenta racha y celebra al llegar a la meta). Úsala cuando diga «registrar hábito X», «tomé agua», «ya leí», «hice X» siendo X un hábito.",
        "parameters": {"type": "object",
                       "properties": {"name": {"type": "string", "description": "Nombre del hábito"},
                                      "count": {"type": "number", "description": "Cuántas veces lo cumplió ahora (default 1)"}},
                       "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "uncheck_habit",
        "description": "Quita UN registro del hábito de hoy (por si se registró por error). Úsala cuando diga «me equivoqué», «quita el registro de X», «sin querer registré X».",
        "parameters": {"type": "object",
                       "properties": {"name": {"type": "string", "description": "Nombre del hábito"}},
                       "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "delete_habit",
        "description": "BORRA un hábito de la lista (se puede deshacer). Úsala cuando diga «borra el hábito X», «elimina el hábito X», «ya no quiero el hábito X».",
        "parameters": {"type": "object",
                       "properties": {"name": {"type": "string", "description": "Nombre del hábito a borrar"}},
                       "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "habit_status",
        "description": "Resumen de los hábitos de hoy: progreso y rachas. Úsala cuando diga «cómo van mis hábitos», «mi progreso de hoy».",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "focus",
        "description": "Inicia un bloque de enfoque o temporizador con cuenta atrás visible en la isla; al terminar NEXUS lo anuncia en voz alta. Úsala cuando diga «enfoque 25 minutos», «concéntreme 25 minutos», «temporizador de 5 minutos», «cuenta 10 minutos».",
        "parameters": {"type": "object",
                       "properties": {"minutes": {"type": "number", "description": "Duración en minutos (default 25)"}},
                       "required": ["minutes"]}}},
    {"type": "function", "function": {
        "name": "stop_timer",
        "description": "Cancela el temporizador de enfoque activo. Úsala cuando diga «cancela el temporizador», «ya no necesito el enfoque».",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "draft_email",
        "description": "Prepara un correo GMail dictado por Dante y abre un diálogo en pantalla para que ponga la dirección, edite el texto y envíe. Úsala cuando diga «envía un correo», «mándale un correo», «envía este correo» y te diga el contenido. El mensaje dictado va COMPLETO en body; la dirección NO se dicta (se escribe en el diálogo; solo ponla en to si Dante la dijo claramente).",
        "parameters": {"type": "object",
                       "properties": {
                           "body": {"type": "string", "description": "El mensaje del correo, completo"},
                           "subject": {"type": "string", "description": "Asunto corto (opcional)"},
                           "to": {"type": "string", "description": "Dirección del destinatario SOLO si la dijo claramente (opcional)"}},
                       "required": ["body"]}}},
    {"type": "function", "function": {
        "name": "send_email",
        "description": "Envía YA un correo GMail con la cuenta configurada de Dante (smtp.gmail.com). Úsala SOLO cuando el destinatario ya está confirmado; para correos dictados por voz usa draft_email.",
        "parameters": {"type": "object",
                       "properties": {
                           "to": {"type": "string", "description": "Dirección del destinatario"},
                           "subject": {"type": "string", "description": "Asunto"},
                           "body": {"type": "string", "description": "El mensaje"}},
                       "required": ["to", "body"]}}},
    {"type": "function", "function": {
        "name": "github_push",
        "description": "Hace commit de TODOS los cambios de una carpeta y push al repo de GitHub (las credenciales de GitHub Desktop ya están guardadas). Úsala cuando diga «en esta carpeta hice cambios, haz commit y push», «sube los cambios de X», «commit y push al repo Y».",
        "parameters": {"type": "object",
                       "properties": {
                           "folder": {"type": "string", "description": "Carpeta del proyecto (ruta completa, ej: C:\\\\Users\\\\Dante\\\\proyectos\\\\web)"},
                           "repo": {"type": "string", "description": "Nombre del repo de GitHub (opcional)"},
                           "message": {"type": "string", "description": "Mensaje del commit (opcional)"}},
                       "required": ["folder"]}}},
]

_IMPLEMENTATIONS = {
    "get_time": lambda a: get_time(),
    "get_date": lambda a: get_date(),
    "get_weather": lambda a: get_weather(),
    "weather_data": lambda a: weather_data(),
    "music_info": lambda a: music_info(),
    "music_control": lambda a: music_control(a.get("accion", "")),
    "dopamine_play": lambda a: dopamine_play(),
    "list_music_sessions": lambda a: list_music_sessions(),
    "list_windows": lambda a: list_windows(),
    "focus_window": lambda a: focus_window(a.get("titulo", "")),
    "minimize_all": lambda a: minimize_all(),
    "minimize_window": lambda a: minimize_window(a.get("titulo", "")),
    "maximize_window": lambda a: maximize_window(a.get("titulo", "")),
    "close_window": lambda a: close_window(a.get("titulo", "")),
    "get_volume": lambda a: get_volume(),
    "modo_foco": lambda a: modo_foco(bool(a.get("on", True))),
    "modo_dnd": lambda a: modo_dnd(bool(a.get("on", True))),
    "system_info": lambda a: system_info(),
    "pin_note": lambda a: pin_note(a.get("texto", "")),
    "add_note": lambda a: add_note(a.get("texto", "")),
    "list_notes": lambda a: list_notes(int(a.get("n", 30) or 30)),
    "search_notes": lambda a: search_notes(a.get("q", "")),
    "list_routines": lambda a: list_routines(),
    "run_routine": lambda a: run_routine(a.get("nombre", ""), bool(a.get("dry", False))),
    "guardar_rutina": lambda a: guardar_rutina(a.get("nombre", ""), a.get("texto", "")),
    "borrar_rutina": lambda a: borrar_rutina(a.get("nombre", "")),
    "duplicar_rutina": lambda a: duplicar_rutina(a.get("nombre", "")),
    "get_clipboard": lambda a: get_clipboard(),
    "clipboard_history": lambda a: clipboard_history(int(a.get("n", 20) or 20)),
    "set_clipboard": lambda a: set_clipboard(a.get("texto", "")),
    "get_stats": lambda a: get_stats(int(a.get("dias", 7) or 7)),
    "record_stat": lambda a: record_stat(a.get("evento", "evento")),
    "clip_save": lambda a: clip_save(a.get("texto", "")),
    "open_app": lambda a: open_app(a["name"]),
    "open_website": lambda a: open_website(a.get("url", "")),
    "search_web": lambda a: search_web(a.get("query", "")),
    "play_youtube": lambda a: play_youtube(a.get("query", "")),
    "system_status": lambda a: system_status(),
    "organize_desktop": lambda a: organize_desktop(),
    "set_reminder": lambda a: set_reminder(a.get("message", ""), a.get("when", "")),
    "set_volume": lambda a: set_volume(a.get("percent", 50)),
    "decir": lambda a: decir(a.get("texto", "")),
    "remind_every": lambda a: remind_every(a.get("minutes", 30), a.get("message", "")),
    "stop_reminders": lambda a: stop_reminders(),
    "system_power": lambda a: system_power(a.get("action", ""), a.get("minutes", 0)),
    "create_note": lambda a: create_note(a.get("text", "")),
    "open_folder": lambda a: open_folder(a.get("name", "")),
    "play_local_music": lambda a: play_local_music(a.get("folder", "canciones")),
    "show_desktop": lambda a: show_desktop(),
    "search_online": lambda a: search_online(a.get("query", "")),
    "create_document": lambda a: create_document(a.get("content", ""),
                                                a.get("font", "Calibri"),
                                                a.get("size", 11),
                                                a.get("filename")),
    "remember": lambda a: remember(a.get("text", "")),
    "undo": lambda a: undo(),
    "create_code": lambda a: create_code(a.get("filename", ""), a.get("content", ""),
                                         a.get("language", "python")),
    "read_file": lambda a: read_file(a.get("path", "")),
    "run_python": lambda a: run_python(a.get("code", ""), a.get("filename")),
    "calculate": lambda a: calculate(a.get("expression", "")),
    "list_files": lambda a: list_files(a.get("folder", "escritorio")),
    "look_screen": lambda a: look_screen(),
    "add_task": lambda a: add_task(a.get("text", "")),
    "complete_task": lambda a: complete_task(a.get("match", "")),
    "uncomplete_task": lambda a: uncomplete_task(a.get("match", "")),
    "delete_task": lambda a: delete_task(a.get("match", "")),
    "list_tasks": lambda a: list_tasks(),
    "add_habit": lambda a: add_habit(a.get("name", ""), a.get("goal", 1)),
    "check_habit": lambda a: check_habit(a.get("name", ""), a.get("count", 1)),
    "uncheck_habit": lambda a: uncheck_habit(a.get("name", "")),
    "delete_habit": lambda a: delete_habit(a.get("name", "")),
    "habit_status": lambda a: habit_status(),
    "focus": lambda a: focus(a.get("minutes", 25)),
    "stop_timer": lambda a: stop_timer(),
    "draft_email": lambda a: draft_email(a.get("body", ""),
                                         a.get("subject", ""),
                                         a.get("to", "")),
    "send_email": lambda a: send_email(a.get("to", ""),
                                        a.get("subject", ""),
                                        a.get("body", "")),
    "github_push": lambda a: github_push(a.get("folder", ""),
                                         a.get("repo", ""),
                                         a.get("message", "")),
    "list_reminders": lambda a: list_reminders(),
    "clipboard_clear": lambda a: clipboard_clear(),
}


def execute(name, args):
    """Punto único de ejecución de herramientas; siempre devuelve texto.
    Las listas/dicts salen como JSON (así el JS del panel los parsea
    con JSON.parse y el LLM igual los lee bien)."""
    funcion = _IMPLEMENTATIONS.get(name)
    if funcion is None:
        return f"Herramienta desconocida: {name}"
    try:
        record_stat("tool_" + name)   # estadística: herramienta más usada
        r = funcion(args or {})
        if isinstance(r, str):
            return r
        try:
            return json.dumps(r, ensure_ascii=False)
        except Exception:
            return str(r)
    except Exception as exc:
        return f"Error ejecutando {name}: {exc}"
