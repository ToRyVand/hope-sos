#!/usr/bin/env python3
"""
HOPE SOS COLOMBIA — Board server.

Recibe reportes de los nodos de captura (laptops corriendo rescate.py /
ble_rescate.py + reporter.py) y sirve un RADAR en vivo que cualquiera abre
por link. Solo stdlib, cero dependencias.

    KEY=miclave python3 server.py --port 8090

Endpoints:
    POST /api/report   (header X-Key: KEY)   un nodo envia sus detecciones
    GET  /api/feed?key=KEY                    estado actual (JSON) para el radar
    POST /api/zone      (header X-Key: KEY)   coordinador define el perimetro del derrumbe
    GET  /api/zone?key=KEY                    perimetro actual (compartido, ve todos)
    GET  /api/historial?key=KEY               historial de la operacion (JSON o CSV)
    GET  /?key=KEY                            el dashboard

El navegador NO puede capturar WiFi: la captura vive en los nodos con root.
Este server solo agrega y muestra.

PERSISTENCIA: el estado VIVO vive en memoria (rapido, es lo que se consulta cada
2s), y SQLite es el respaldo durable. Si el proceso se reinicia en medio de una
operacion, el chat de terreno, el perimetro y el historial NO se pierden -- en una
operacion de 72h eso no es una molestia, es perder trabajo de campo irrecuperable.
"""
import argparse
import gzip
import json
import math
import os
import re
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

TTL = 120  # seg sin reportar => el nodo se cae del radar
# DOS ROLES (auditoria pre-lanzamiento):
#   KEY       = coordinador: ve el mapa completo, administra, exporta historial.
#   KEY_ENVIO = solo enviar detecciones. Es la que va DENTRO del APK publico, y se
#               extrae del binario en 30 segundos -- verificado. Por eso no puede
#               leer el mapa ni borrar nada: si se filtra, el peor caso es ruido,
#               no fuga de datos ni sabotaje. Sin KEY_ENVIO definida, se comporta
#               como antes (la KEY sirve para todo) y nada se rompe.
KEY = os.environ.get("KEY", "")
KEY_ENVIO = os.environ.get("KEY_ENVIO", "")
# PUBLICO=1 => en emergencia, cualquiera puede VER el mapa y APORTAR (chat, marcas,
# enviar detecciones) sin clave. Lo destructivo sigue exigiendo la de coordinador:
# borrar el perimetro, resolver marcas de otros y exportar el historial completo.
# Un voluntario tiene que poder ayudar sin pedir permiso; nadie tiene que poder
# borrar el trabajo del equipo ni llevarse la base entera.
PUBLICO = os.environ.get("PUBLICO", "") == "1"
# Lecturas que NUNCA son publicas, ni con PUBLICO=1. Solo el historial: es la
# operacion ENTERA (todas las ubicaciones, todos los dispositivos, todo el tiempo)
# y ademas es la unica lectura pesada. Ver el perimetro SI es publico -- saber donde
# se esta buscando ayuda a quien quiere sumarse; lo que se protege es MODIFICARLO.
SOLO_COORD = ("/api/historial",)
HERE = os.path.dirname(os.path.abspath(__file__))
LIB_DIR = os.path.join(HERE, "lib")   # assets estaticos (leaflet), publicos sin key
DB_PATH = os.environ.get("DB", os.path.join(HERE, "hope.db"))

nodes = {}                 # node_id -> {"lat","lon","acc","t","dets":[...]}
msgs = []                  # chat: [{"id","node","msg","lat","lon","acc","t"}]
CHAT_MAX = 200             # tope de mensajes en memoria (va el mas reciente)
zone = {"points": [], "t": 0}   # perimetro del derrumbe: [[lat,lon],...], compartido
marcas = []                # pines y anuncios que pone la gente en el mapa
MARCAS_MAX = 500           # tope en memoria; la DB guarda todas
NODOS_MAX = 5000           # tope de nodos vivos: mas que eso es abuso, no operacion
FEED_MAX_NODOS = 600       # tope de nodos por respuesta (ver nota en snapshot)
FEED_MAX_DETS = 8000       # tope de detecciones por respuesta: lo que define el PESO
DETS_MAX = 200             # detecciones por reporte
lock = threading.Lock()

# Tipos de marca. El server NO valida contra esta lista (un equipo puede inventar
# uno propio y el board lo muestra como generico) -- pero define los que la UI ofrece.
TIPOS_MARCA = ("auxilio", "excavar", "peligro", "herido", "recurso", "bloqueo",
               "despejado", "aviso")

# ---------------- persistencia (SQLite, stdlib) ----------------
# El estado vivo sigue en memoria: SQLite es el respaldo, no el camino caliente.
# Un reinicio no puede costar el chat de terreno ni el historial de la operacion.
db = None
db_lock = threading.Lock()


def db_init():
    global db
    db = sqlite3.connect(DB_PATH, check_same_thread=False)
    db.execute("PRAGMA journal_mode=WAL")      # lecturas no bloquean escrituras
    db.execute("PRAGMA synchronous=NORMAL")    # durable ante crash del proceso; rapido
    db.executescript("""
      CREATE TABLE IF NOT EXISTS reportes(
        t REAL, node TEXT, lat REAL, lon REAL, acc REAL, label TEXT, note TEXT, caps TEXT);
      CREATE TABLE IF NOT EXISTS detecciones(
        t REAL, node TEXT, mac TEXT, rssi INTEGER, cls TEXT, label TEXT, hz INTEGER,
        lat REAL, lon REAL);
      CREATE TABLE IF NOT EXISTS chat(
        id INTEGER PRIMARY KEY, t REAL, node TEXT, msg TEXT, lat REAL, lon REAL, acc REAL);
      CREATE TABLE IF NOT EXISTS zona(t REAL, points TEXT);
      CREATE TABLE IF NOT EXISTS marcas(
        id INTEGER PRIMARY KEY, t REAL, tipo TEXT, texto TEXT, lat REAL, lon REAL,
        radio REAL, autor TEXT, resuelta INTEGER DEFAULT 0, t_resuelta REAL);
      CREATE INDEX IF NOT EXISTS ix_det_t ON detecciones(t);
      CREATE INDEX IF NOT EXISTS ix_rep_t ON reportes(t);
    """)
    db.commit()


GUARDA_MIN_S = 30      # no guardar el mismo par (nodo,mac) mas seguido que esto
GUARDA_MOV_M = 15      # ...salvo que el nodo se haya movido mas que esto
GUARDA_RSSI = 6        # ...o que la señal haya cambiado de forma significativa
_ultimo_guardado = {}  # (nodo,mac) -> (t, lat, lon, rssi)


def _vale_guardar(nid, mac, t, lat, lon, rssi):
    """Deduplicacion temporal. Cada nodo reporta cada 3s: guardar TODO significa
    escribir el mismo reloj 1200 veces por hora. Medido: 300 nodos = 73 GB en 72h,
    lo que llenaria el disco y tumbaria el servicio EN PLENA OPERACION.

    Se guarda solo si pasa algo que un informe necesitaria saber: pasaron 30s, el
    nodo se movio, o la señal cambio (se acerco/alejo del dispositivo). Asi el
    historial conserva la trayectoria util y descarta la repeticion."""
    k = (nid, mac)
    ant = _ultimo_guardado.get(k)
    if ant is None:
        _ultimo_guardado[k] = (t, lat, lon, rssi)
        return True
    at, ala, alo, arssi = ant
    if t - at >= GUARDA_MIN_S:
        pass
    elif rssi is not None and arssi is not None and abs(rssi - arssi) >= GUARDA_RSSI:
        pass
    elif (lat is not None and ala is not None and
          math.hypot((lat - ala) * 111320, (lon - alo) * 111320 *
                     math.cos(math.radians(lat))) >= GUARDA_MOV_M):
        pass
    else:
        return False
    _ultimo_guardado[k] = (t, lat, lon, rssi)
    return True


def db_guardar_reporte(nid, n):
    """Guarda el reporte y sus detecciones (deduplicadas). Best-effort: si la DB
    falla, el server sigue funcionando en memoria -- perder historial es malo, perder
    el radar en vivo durante un rescate es peor."""
    try:
        t, lat, lon = n["t"], n["lat"], n["lon"]
        filas = [(t, nid, d.get("mac"), d.get("rssi"), d.get("cls"), d.get("label"),
                  d.get("hz"), lat, lon)
                 for d in n["dets"] if isinstance(d, dict)
                 and _vale_guardar(nid, d.get("mac"), t, lat, lon, d.get("rssi"))]
        guardar_rep = _vale_guardar(nid, "", t, lat, lon, None)
        if not filas and not guardar_rep:
            return
        with db_lock:
            if guardar_rep:
                db.execute("INSERT INTO reportes VALUES(?,?,?,?,?,?,?,?)",
                           (t, nid, lat, lon, n["acc"], n["label"], n["note"],
                            json.dumps(n["caps"])))
            if filas:
                db.executemany("INSERT INTO detecciones VALUES(?,?,?,?,?,?,?,?,?)", filas)
            db.commit()
    except Exception:
        pass


def db_guardar_chat(m):
    try:
        with db_lock:
            db.execute("INSERT OR REPLACE INTO chat VALUES(?,?,?,?,?,?,?)",
                       (m["id"], m["t"], m["node"], m["msg"], m["lat"], m["lon"], m["acc"]))
            db.commit()
    except Exception:
        pass


def _max_marca_id():
    """Mayor id usado alguna vez (incluye resueltas). Evita reusar ids tras un
    reinicio, que pisaria marcas viejas en el historial."""
    try:
        with db_lock:
            r = db.execute("SELECT MAX(id) FROM marcas").fetchone()
        return r[0] or 0
    except Exception:
        return int(time.time())


def db_guardar_marca(m):
    try:
        with db_lock:
            db.execute("INSERT OR REPLACE INTO marcas VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (m["id"], m["t"], m["tipo"], m["texto"], m["lat"], m["lon"],
                        m["radio"], m["autor"], int(m["resuelta"]), m.get("t_resuelta")))
            db.commit()
    except Exception:
        pass


def db_guardar_zona(z):
    try:
        with db_lock:
            db.execute("DELETE FROM zona")
            db.execute("INSERT INTO zona VALUES(?,?)", (z["t"], json.dumps(z["points"])))
            db.commit()
    except Exception:
        pass


RETENCION_DIAS = float(os.environ.get("RETENCION_DIAS", "10"))


def db_purgar():
    """Borra historial mas viejo que RETENCION_DIAS. Una operacion dura dias, no
    meses: sin esto la DB crece sin techo y termina llenando el disco del VPS en
    plena emergencia. Corre en background cada hora, no en el camino de un request."""
    while True:
        time.sleep(3600)
        try:
            corte = time.time() - RETENCION_DIAS * 86400
            with db_lock:
                db.execute("DELETE FROM detecciones WHERE t < ?", (corte,))
                db.execute("DELETE FROM reportes WHERE t < ?", (corte,))
                db.commit()
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            # el dict de dedup tambien se limpia: nodos que ya no existen
            viejos = [k for k, v in _ultimo_guardado.items() if v[0] < time.time() - 3600]
            for k in viejos:
                _ultimo_guardado.pop(k, None)
        except Exception:
            pass


def db_restaurar():
    """Al arrancar, recupera lo que no se puede perder: el chat completo de la
    operacion y el perimetro. Los NODOS no se restauran a proposito: un nodo que
    no reporta hace 2 minutos ya no esta ahi, mostrarlo seria mentir."""
    try:
        with db_lock:
            for r in db.execute("SELECT id,t,node,msg,lat,lon,acc FROM chat "
                                "ORDER BY id DESC LIMIT ?", (CHAT_MAX,)).fetchall():
                msgs.append({"id": r[0], "t": r[1], "node": r[2], "msg": r[3],
                             "lat": r[4], "lon": r[5], "acc": r[6]})
            msgs.reverse()
            z = db.execute("SELECT t,points FROM zona").fetchone()
            if z:
                zone["t"], zone["points"] = z[0], json.loads(z[1])
            # las marcas SIN resolver se restauran siempre: son avisos activos de
            # campo (peligro, herido, excavar aqui) que no pueden desaparecer porque
            # el server se reinicio. Las resueltas quedan solo en el historial.
            for r in db.execute(
                    "SELECT id,t,tipo,texto,lat,lon,radio,autor,resuelta,t_resuelta "
                    "FROM marcas WHERE resuelta=0 ORDER BY id DESC LIMIT ?",
                    (MARCAS_MAX,)).fetchall():
                marcas.append({"id": r[0], "t": r[1], "tipo": r[2], "texto": r[3],
                               "lat": r[4], "lon": r[5], "radio": r[6], "autor": r[7],
                               "resuelta": bool(r[8]), "t_resuelta": r[9]})
            marcas.reverse()
        if msgs or zone["points"] or marcas:
            print(f"Restaurado: {len(msgs)} mensajes de chat, "
                  f"{len(zone['points'])} puntos de perimetro, "
                  f"{len(marcas)} marcas activas")
    except Exception as e:
        print(f"AVISO: no se pudo restaurar el estado previo ({e}). Se arranca limpio.")

# Ciudades de Colombia para clasificar los nodos. ponytail: tabla fija, sin geocoding
# ni API externa -- en emergencia no se puede depender de un servicio de terceros, y
# para "de que ciudad es este nodo" alcanza con la mas cercana dentro de un radio.
# Agregar una ciudad = una linea.
#
# `prio=True` = zona afectada en la emergencia actual (2026-08-11: Chocó, Cali,
# Manizales, Pereira). El board las lista primero aunque tengan menos nodos.
# Chocó es departamento, no una ciudad: se listan sus municipios mas poblados.
CIUDADES = [
    # --- zonas afectadas (prioritarias) ---
    ("Cali", 3.4516, -76.5320, True),
    ("Manizales", 5.0689, -75.5174, True),
    ("Pereira", 4.8133, -75.6961, True),
    ("Quibdó (Chocó)", 5.6947, -76.6611, True),
    ("Istmina (Chocó)", 5.1594, -76.6847, True),
    ("Tadó (Chocó)", 5.2656, -76.5614, True),
    ("Riosucio (Chocó)", 7.4394, -77.1200, True),
    ("Bahía Solano (Chocó)", 6.2231, -77.4053, True),
    ("Nuquí (Chocó)", 5.7089, -77.2703, True),
    ("Condoto (Chocó)", 5.0906, -76.6483, True),
    # --- resto del pais ---
    ("Bogotá", 4.7110, -74.0721, False), ("Medellín", 6.2442, -75.5812, False),
    ("Barranquilla", 10.9685, -74.7813, False), ("Cartagena", 10.3910, -75.4794, False),
    ("Cúcuta", 7.8939, -72.5078, False), ("Bucaramanga", 7.1193, -73.1227, False),
    ("Santa Marta", 11.2408, -74.1990, False), ("Ibagué", 4.4389, -75.2322, False),
    ("Villavicencio", 4.1420, -73.6266, False), ("Pasto", 1.2136, -77.2811, False),
    ("Neiva", 2.9273, -75.2819, False), ("Armenia", 4.5339, -75.6811, False),
    ("Popayán", 2.4448, -76.6147, False), ("Buenaventura", 3.8801, -77.0312, False),
    ("Tunja", 5.5353, -73.3678, False), ("Florencia", 1.6144, -75.6062, False),
    ("Riohacha", 11.5444, -72.9072, False), ("Sincelejo", 9.3047, -75.3978, False),
    ("Montería", 8.7479, -75.8814, False), ("Valledupar", 10.4631, -73.2532, False),
    ("Mocoa", 1.1519, -76.6483, False), ("Yopal", 5.3378, -72.3959, False),
]
CIUDAD_RADIO_KM = 40   # mas lejos que esto se reporta como "Otra zona"


def num(v):
    """A float, o None si no se puede. Rechaza NaN/inf: se cuelan por JSON y
    envenenan cualquier calculo posterior (distancias, promedios, bbox)."""
    try:
        f = float(v)
        return f if -1e12 < f < 1e12 and f == f else None    # f==f descarta NaN
    except (TypeError, ValueError):
        return None


def anonimo(s):
    """Quita el nombre propio del nombre de un dispositivo BLE.

    Los aparatos se anuncian como "LE-Bose de Juanes" o "AirPods de María": eso es
    un dato personal (nombre + ubicacion + hora) y para el rescate NO aporta nada
    -- saber que hay un wearable en ese punto sirve igual que saber de quien es.
    Se conserva la marca/modelo (util para clasificar) y se corta el nombre.

    Se hace en el SERVER y no en la app: asi protege tambien a los celulares que
    no actualicen, y a cualquier cliente futuro que hable el mismo contrato.
    """
    if not s:
        return s
    # "X de Juan" / "X of Juan" -> "X" ; "Juan's X" -> "X"
    s = re.split(r"\s+(?:de|of)\s+\S+.*$", s, maxsplit=1, flags=re.IGNORECASE)[0]
    s = re.sub(r"^\S+['’]s\s+", "", s)
    return s.strip()


def limpio(s, tope):
    """Quita caracteres de control (NUL de terminador C, etc) y recorta.
    Un solo texto sucio rompe el JSON del feed completo -- se filtra al entrar."""
    return "".join(c for c in s if c >= " " or c in "\t")[:tope].strip()


def ciudad_de(lat, lon):
    """Ciudad mas cercana dentro del radio: se calcula SOLA cuando el nodo manda su
    GPS, nadie tiene que elegir nada. None si no hay GPS o esta lejos de todas.
    Distancia plana con correccion por coseno: a escala de decenas de km el error
    frente a haversine es despreciable y no justifica el costo."""
    if lat is None or lon is None:
        return None
    mejor, mejor_d = None, CIUDAD_RADIO_KM
    for nombre, cla, clo, _prio in CIUDADES:
        dy = (lat - cla) * 111.32
        dx = (lon - clo) * 111.32 * math.cos(math.radians(lat))
        d = math.hypot(dx, dy)
        if d < mejor_d:
            mejor, mejor_d = nombre, d
    return mejor


PRIORITARIAS = {n for n, _la, _lo, p in CIUDADES if p}
ZONA_RADIO_KM = 25   # nodos a menos de esto se agrupan como la misma zona de operacion


def agrupar_zonas(vivos):
    """Agrupa los nodos vivos en zonas de operacion POR CERCANIA, en el momento.

    Las zonas se crean SOLAS donde aparecen los equipos: si hay un derrumbe en un
    corregimiento que no figura en ninguna tabla, igual aparece como zona propia con
    su nombre calculado. La lista CIUDADES solo se usa para PONERLE NOMBRE a la zona
    (la ciudad conocida mas cercana); si no hay ninguna cerca, se nombra por sus
    coordenadas. Nunca se pierde una zona por no estar en una lista fija.

    ponytail: clustering codicioso de un paso -- O(n * zonas), suficiente para cientos
    de nodos y sin dependencias. No es k-means ni DBSCAN: no hace falta.
    """
    zonas = []
    for _nid, n in vivos:
        # num() aunque ya se valida al entrar: esta funcion hace aritmetica y un
        # TypeError aca deja SIN FEED a toda la operacion. Defensa en profundidad.
        la, lo = num(n.get("lat")), num(n.get("lon"))
        dets = len(n.get("dets") or [])
        if la is None or lo is None:                    # sin GPS: no se puede ubicar
            z = next((z for z in zonas if z["ciudad"] == "Sin ubicación"), None)
            if not z:
                z = {"ciudad": "Sin ubicación", "nodos": 0, "dets": 0, "prio": False,
                     "lat": None, "lon": None, "_sl": 0.0, "_so": 0.0}
                zonas.append(z)
            z["nodos"] += 1; z["dets"] += dets
            continue
        # zona existente mas cercana dentro del radio
        mejor, mejor_d = None, ZONA_RADIO_KM
        for z in zonas:
            if z["lat"] is None:
                continue
            dy = (la - z["lat"]) * 111.32
            dx = (lo - z["lon"]) * 111.32 * math.cos(math.radians(la))
            d = math.hypot(dx, dy)
            if d < mejor_d:
                mejor, mejor_d = z, d
        if mejor is None:                               # zona NUEVA, creada en el momento
            mejor = {"ciudad": None, "nodos": 0, "dets": 0, "prio": False,
                     "lat": la, "lon": lo, "_sl": 0.0, "_so": 0.0}
            zonas.append(mejor)
        mejor["nodos"] += 1
        mejor["dets"] += dets
        mejor["_sl"] += la
        mejor["_so"] += lo
        mejor["lat"] = mejor["_sl"] / mejor["nodos"]    # centro = promedio de sus nodos
        mejor["lon"] = mejor["_so"] / mejor["nodos"]

    for z in zonas:
        z.pop("_sl", None); z.pop("_so", None)
        if z["ciudad"] is None:
            # nombre: la ciudad conocida mas cercana, o las coordenadas si no hay ninguna
            z["ciudad"] = ciudad_de(z["lat"], z["lon"]) or f"Zona {z['lat']:.3f}, {z['lon']:.3f}"
        z["prio"] = z["ciudad"] in PRIORITARIAS
    # zonas afectadas primero, despues por cantidad de equipos
    return sorted(zonas, key=lambda z: (not z["prio"], -z["nodos"], z["ciudad"]))


def snapshot(bbox=None, since=None):
    """Estado vivo, purgando nodos vencidos. ponytail: purga por lectura, alcanza.

    El server SIEMPRE guarda todo (todas las ciudades, todos los nodos). Los filtros
    son solo para lo que cada navegador se BAJA -- con varias ciudades afectadas a la
    vez, un rescatista en Cali no necesita descargar los nodos de Medellin cada 2s.
    Sin parametros devuelve el estado completo, igual que siempre.

    bbox  = (lat_min, lon_min, lat_max, lon_max): solo nodos dentro del mapa visible.
            Los nodos SIN GPS se incluyen siempre (no se pueden ubicar, pero existen).
    since = epoch: solo nodos que reportaron despues de ese momento (delta).
            Devuelve ademas `ids` con TODOS los ids vigentes (baratos: son strings
            cortos) para que el cliente borre los que ya no estan. Sin eso un delta
            dejaria nodos fantasma en el mapa para siempre.
    """
    now = time.time()
    with lock:
        for nid in [n for n, d in nodes.items() if now - d["t"] > TTL]:
            del nodes[nid]
        vivos = list(nodes.items())

    def dentro(n):
        if bbox is None:
            return True
        la, lo = num(n.get("lat")), num(n.get("lon"))
        if la is None or lo is None:
            return True      # sin GPS: no se puede filtrar por area, se manda igual
        la1, lo1, la2, lo2 = bbox
        return la1 <= la <= la2 and lo1 <= lo <= lo2

    sel = [(nid, n) for nid, n in vivos if dentro(n)]
    # Tope duro de respuesta. Medido en auditoria: 2500 nodos con 200 detecciones cada
    # uno = feed de 13 MB, y un cliente viejo que no mande ?bbox lo bajaria CADA 2s
    # (400 MB/min). Se limita por PESO (detecciones), no por cantidad de nodos: 600
    # nodos gordos pesan mas que 2500 flacos. Se priorizan los que reportaron mas
    # reciente -- son los que estan trabajando ahora. `total` sigue diciendo la verdad.
    sel.sort(key=lambda kv: kv[1]["t"], reverse=True)
    if len(sel) > FEED_MAX_NODOS:
        sel = sel[:FEED_MAX_NODOS]
    acum, corte = 0, len(sel)
    for i, (_nid, n) in enumerate(sel):
        acum += 1 + len(n.get("dets") or [])
        if acum > FEED_MAX_DETS:
            corte = i + 1
            break
    sel = sel[:corte]

    zonas = agrupar_zonas(vivos)
    out = {
        "now": now,
        "total": len(vivos),          # cuantos hay EN TODO EL PAIS (aunque no se manden)
        "ciudades": zonas,
        "nodes": [dict(n, id=nid, ciudad=ciudad_de(n.get("lat"), n.get("lon")),
                       age=round(now - n["t"], 1))
                  for nid, n in sel if since is None or n["t"] > since],
    }
    if since is not None:
        out["ids"] = [nid for nid, _ in sel]   # set vigente completo: el cliente purga con esto
    return out


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        # gzip cuando el cliente lo acepta y el cuerpo lo justifica. En campo el cuello
        # de botella no es el CPU del server sino los DATOS MOVILES del rescatista:
        # el JSON del feed comprime ~85%. Umbral de 1KB: comprimir algo mas chico
        # cuesta mas bytes de los que ahorra.
        if len(b) > 1024 and "gzip" in self.headers.get("Accept-Encoding", ""):
            b = gzip.compress(b, 6)
            self.send_response(code)
            self.send_header("Content-Encoding", "gzip")
        else:
            self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass  # silencio

    def _lib(self, path):
        """Sirve /lib/* (leaflet local, sin CDN). Publico: no lleva datos del board.
        Anti path-traversal: el archivo debe resolver dentro de LIB_DIR."""
        rel = path[len("/lib/"):]
        full = os.path.realpath(os.path.join(LIB_DIR, rel))
        if not full.startswith(os.path.realpath(LIB_DIR) + os.sep) or not os.path.isfile(full):
            return self._send(404, '{"error":"not found"}')
        ctype = ("text/css" if full.endswith(".css")
                 else "application/javascript" if full.endswith(".js")
                 else "image/png" if full.endswith(".png") else "application/octet-stream")
        with open(full, "rb") as f:
            return self._send(200, f.read(), ctype)

    def handle_one_request(self):
        """Red de seguridad: un bug en CUALQUIER endpoint no puede cortar la conexion
        sin respuesta ni matar el hilo. En una operacion nacional el board tiene que
        seguir respondiendo aunque un dato raro rompa una rama del codigo."""
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            pass                       # el cliente se fue: normal en movil con mala señal
        except Exception:
            try:
                self._send(500, '{"error":"interno"}')
            except Exception:
                pass

    def _puede_leer(self, path, key):
        """True si esta peticion de lectura esta autorizada.
        Con PUBLICO=1 cualquiera lee el mapa; el historial completo nunca es publico
        (es la operacion entera, incluyendo ubicaciones de personas atrapadas)."""
        if not KEY:
            return True
        if key == KEY:
            return True
        return PUBLICO and path not in SOLO_COORD

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        key = (q.get("key") or [""])[0]
        if u.path.startswith("/lib/"):
            return self._lib(u.path)
        # La app y su pagina de instalacion son PUBLICAS a proposito: no contienen
        # datos de la operacion, y gatearlas con la clave de coordinador obligaria a
        # repartir esa clave para que alguien pueda instalar la app -- justo lo que la
        # separacion de roles evita. El APK trae su propia clave de solo-envio.
        if u.path == "/hope-sos-colombia.apk":
            full = os.path.join(HERE, "hope-sos-colombia.apk")
            if not os.path.isfile(full):
                return self._send(404, '{"error":"not found"}')
            with open(full, "rb") as f:
                return self._send(200, f.read(), "application/vnd.android.package-archive")
        # /sos: la baliza preventiva (renombrar el hotspot a SOS-...). Vive en el otro
        # dominio pero se redirige desde aca: en emergencia la gente recuerda UN solo
        # sitio, y un link que no lleva a ningun lado cuesta tiempo que no hay.
        if u.path in ("/sos", "/sos/"):
            self.send_response(302)
            self.send_header("Location", "https://TU-BALIZA.example")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        # /app es alias de la pagina de instalacion: un link corto se difunde y se
        # dicta por radio mucho mejor que "/instalar-apk.html" en una emergencia.
        if u.path in ("/instalar-apk.html", "/app", "/app/"):
            with open(os.path.join(HERE, "instalar-apk.html"), encoding="utf-8") as f:
                html = f.read().replace("REEMPLAZAR_KEY", "")
            return self._send(200, html, "text/html; charset=utf-8")
        if u.path == "/api/feed":
            if not self._puede_leer(u.path, key):
                return self._send(403, '{"error":"key"}')
            # filtros OPCIONALES: sin ellos devuelve todo, como siempre.
            # ?bbox=lat1,lon1,lat2,lon2  -> solo lo que entra en el mapa visible
            # ?since=<epoch>             -> solo lo que cambio desde entonces
            bbox = since = None
            try:
                raw = (q.get("bbox") or [""])[0]
                if raw:
                    p = [float(x) for x in raw.split(",")]
                    if len(p) == 4:
                        bbox = (min(p[0], p[2]), min(p[1], p[3]), max(p[0], p[2]), max(p[1], p[3]))
                raw = (q.get("since") or [""])[0]
                if raw:
                    since = float(raw)
            except ValueError:
                pass   # parametro malformado: se ignora y devuelve todo (nunca falla)
            return self._send(200, json.dumps(snapshot(bbox, since)))
        if u.path == "/api/zone":
            if not self._puede_leer(u.path, key):
                return self._send(403, '{"error":"key"}')
            with lock:
                return self._send(200, json.dumps(zone))
        if u.path == "/api/marcas":
            if not self._puede_leer(u.path, key):
                return self._send(403, '{"error":"key"}')
            with lock:
                return self._send(200, json.dumps({"now": time.time(), "marcas": marcas}))
        if u.path == "/api/historial":
            # Historial de la operacion para informes (UNGRD, Bomberos) y reanalisis.
            # ?desde=<epoch> ?hasta=<epoch> ?formato=csv  ?limite=N
            if not self._puede_leer(u.path, key):
                return self._send(403, '{"error":"key"}')
            try:
                desde = float((q.get("desde") or ["0"])[0])
                hasta = float((q.get("hasta") or [str(time.time() + 1)])[0])
                limite = min(int((q.get("limite") or ["50000"])[0]), 200000)
            except ValueError:
                return self._send(400, '{"error":"parametros"}')
            with db_lock:
                filas = db.execute(
                    "SELECT t,node,mac,rssi,cls,label,hz,lat,lon FROM detecciones "
                    "WHERE t>=? AND t<=? ORDER BY t LIMIT ?", (desde, hasta, limite)).fetchall()
            if (q.get("formato") or [""])[0] == "csv":
                out = ["utc,epoch,nodo,mac,rssi,clase,etiqueta,hz,lat,lon"]
                for f in filas:
                    utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(f[0]))
                    campos = [utc, f"{f[0]:.0f}"] + [str(x if x is not None else "") for x in f[1:]]
                    out.append(",".join('"' + c.replace('"', '""') + '"' if "," in c or '"' in c
                                        else c for c in campos))
                return self._send(200, "\n".join(out), "text/csv; charset=utf-8")
            return self._send(200, json.dumps({
                "desde": desde, "hasta": hasta, "filas": len(filas),
                "detecciones": [dict(zip(
                    ("t", "node", "mac", "rssi", "cls", "label", "hz", "lat", "lon"), f))
                    for f in filas]}))
        if u.path == "/api/chat":
            if not self._puede_leer(u.path, key):
                return self._send(403, '{"error":"key"}')
            after = 0
            try:
                after = int((q.get("after") or ["0"])[0])
            except ValueError:
                pass
            with lock:
                out = [m for m in msgs if m["id"] > after]
            return self._send(200, json.dumps({"now": time.time(), "messages": out}))
        if u.path in ("/", "/index.html"):
            if not self._puede_leer(u.path, key):
                return self._send(200,
                    "<h1>HOPE SOS COLOMBIA</h1><p>Falta la clave de acceso. "
                    "Pídale el link completo a su coordinador.</p>",
                    "text/html; charset=utf-8")
            with open(os.path.join(HERE, "dashboard.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        self._send(404, '{"error":"not found"}')

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/report", "/api/chat", "/api/zone", "/api/marcas"):
            return self._send(404, '{"error":"not found"}')
        k = self.headers.get("X-Key")
        # Quien puede hacer que:
        #  - coordinador (KEY): todo.
        #  - APK publica (KEY_ENVIO): solo enviar detecciones.
        #  - publico sin clave (PUBLICO=1): aportar (chat, marcas, reportes), pero
        #    NUNCA borrar el perimetro ni resolver marcas de otros. Un voluntario
        #    tiene que poder ayudar sin permiso; nadie tiene que poder destruir el
        #    trabajo del equipo.
        # el cuerpo se lee UNA sola vez: `resolver` decide el permiso y ademas se usa
        # abajo. Leer dos veces del socket devolveria vacio en la segunda.
        n = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, '{"error":"json"}')
        if not isinstance(data, dict):
            return self._send(400, '{"error":"json"}')
        resolviendo = path == "/api/marcas" and data.get("resolver") is not None
        if not KEY or k == KEY:
            permitido = True                                   # coordinador: todo
        elif path == "/api/report" and KEY_ENVIO and k == KEY_ENVIO:
            permitido = True                                   # APK: solo enviar
        elif PUBLICO and path in ("/api/report", "/api/chat"):
            permitido = True                                   # publico: aportar
        elif PUBLICO and path == "/api/marcas" and not resolviendo:
            permitido = True          # poner marcas si, resolver las de otros no
        else:
            permitido = False
        if not permitido:
            return self._send(403, '{"error":"key"}')
        if path == "/api/report":
            nid = limpio(str(data.get("node", "?")), 40)
            # AUDITORIA pre-lanzamiento: un cliente que mandaba lat="3.45" (texto)
            # tumbaba /api/feed para TODA la operacion (TypeError en agrupar_zonas).
            # Un solo cliente mal programado no puede dejar ciego al pais entero:
            # se normaliza a numero o None, y `detections` se fuerza a lista.
            lat, lon, acc = num(data.get("lat")), num(data.get("lon")), num(data.get("acc"))
            if lat is None or lon is None or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
                lat = lon = None          # coordenada imposible: se trata como sin GPS
            crudo = data.get("detections")
            dets = crudo[:DETS_MAX] if isinstance(crudo, list) else []
            # Los nombres BLE crudos traen basura (bytes nulos de terminador C, control
            # chars). Un solo nombre corrupto rompe el JSON de TODO el feed y deja al
            # board entero sin datos -- visto en campo. Se limpia al ENTRAR, una vez,
            # en vez de esperar que cada cliente sepa defenderse.
            for d in dets:
                if isinstance(d, dict) and d.get("label"):
                    # anonimo() ANTES de guardar: el nombre propio no entra ni al
                    # feed ni a la DB ni al historial exportable
                    d["label"] = anonimo(limpio(str(d["label"]), 60))
            with lock:
                # techo de nodos: sin esto, un cliente con id aleatorio por request
                # llena la RAM del server. Se descarta el mas viejo, no el nuevo:
                # un nodo que reporta AHORA importa mas que uno de hace 2 minutos.
                if nid not in nodes and len(nodes) >= NODOS_MAX:
                    viejo = min(nodes, key=lambda k: nodes[k]["t"])
                    del nodes[viejo]
                nodes[nid] = {
                    "lat": lat, "lon": lon,
                    "acc": acc, "t": time.time(),
                    "dets": dets,
                    "label": limpio(str(data.get("label") or ""), 40),
                    "note": limpio(str(data.get("note") or ""), 280),
                    "caps": [limpio(str(c), 20) for c in (data.get("caps") or [])][:8],
                }
                snap = nodes[nid]
            db_guardar_reporte(nid, snap)
        elif path == "/api/marcas":
            # Marcar un punto o zona en el mapa: lo ve todo el equipo al instante.
            # `resolver: <id>` cierra una marca existente en vez de crear una nueva --
            # en campo importa tanto "hay peligro aca" como "ya esta resuelto".
            rid = data.get("resolver")
            if rid is not None:
                with lock:
                    for m in marcas:
                        if m["id"] == rid:
                            m["resuelta"] = True
                            m["t_resuelta"] = time.time()
                            snap = dict(m)
                            break
                    else:
                        return self._send(404, '{"error":"no existe"}')
                    marcas[:] = [m for m in marcas if not m["resuelta"]]
                db_guardar_marca(snap)
                return self._send(200, '{"ok":true}')
            texto = limpio(str(data.get("texto") or ""), 200)
            tipo = limpio(str(data.get("tipo") or "aviso"), 20)
            try:
                lat, lon = float(data["lat"]), float(data["lon"])
                radio = min(float(data.get("radio") or 0), 2000)   # 0 = pin, >0 = area
            except (KeyError, TypeError, ValueError):
                return self._send(400, '{"error":"lat/lon"}')
            with lock:
                # id monotonico aunque se hayan restaurado marcas de la DB o se hayan
                # resuelto las ultimas: max(existentes)+1, nunca colisiona
                mid = max((m["id"] for m in marcas), default=_max_marca_id()) + 1
                nueva = {"id": mid, "t": time.time(), "tipo": tipo, "texto": texto,
                         "lat": lat, "lon": lon, "radio": radio,
                         "autor": limpio(str(data.get("autor") or "?"), 40),
                         "resuelta": False, "t_resuelta": None}
                marcas.append(nueva)
                if len(marcas) > MARCAS_MAX:
                    del marcas[: len(marcas) - MARCAS_MAX]
            db_guardar_marca(nueva)
            return self._send(200, json.dumps({"ok": True, "id": mid}))
        elif path == "/api/zone":
            pts = data.get("points", [])
            if not isinstance(pts, list) or len(pts) > 100:
                return self._send(400, '{"error":"points"}')
            with lock:
                zone["points"] = [[float(p[0]), float(p[1])] for p in pts]
                zone["t"] = time.time()
                snap = dict(zone)
            db_guardar_zona(snap)
        else:
            msg = limpio(str(data.get("msg", "")), 500)
            if not msg:
                return self._send(400, '{"error":"msg"}')
            with lock:
                mid = msgs[-1]["id"] + 1 if msgs else 1
                nuevo = {"id": mid, "node": limpio(str(data.get("node", "?")), 40),
                         "msg": msg, "lat": data.get("lat"), "lon": data.get("lon"),
                         "acc": data.get("acc"), "t": time.time()}
                msgs.append(nuevo)
                if len(msgs) > CHAT_MAX:
                    del msgs[: len(msgs) - CHAT_MAX]   # solo en RAM: la DB guarda todo
            db_guardar_chat(nuevo)
        self._send(200, '{"ok":true}')


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--host", default="0.0.0.0")
    a = p.parse_args()
    if not KEY:
        print("AVISO: sin KEY => acceso abierto. Setear KEY=... en produccion.")
    db_init()
    db_restaurar()
    threading.Thread(target=db_purgar, daemon=True).start()
    print(f"HOPE board escuchando en http://{a.host}:{a.port}  (TTL {TTL}s, DB {DB_PATH}, "
          f"retencion {RETENCION_DIAS:g}d)")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
