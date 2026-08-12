#!/usr/bin/env python3
"""
REPORTER — puente entre los sniffers y el board.

NO toca rescate.py ni ble_rescate.py. Lee sus CSV (reusando mapa.cargar) y
hace POST al server cada pocos segundos, con la posicion GPS del nodo.

    python3 reporter.py --server https://TU-SERVIDOR.example \\
        --key MICLAVE --node alfa --lat 3.4516 --lon -76.5320 --acc 8

Corré esto en la misma laptop y carpeta donde corren los sniffers.

IMPORTANTE sobre --lat/--lon: la laptop no tiene GPS propio. Sacá la posicion
de un GPS real (celular: mantené presionado tu punto en Google Maps ->
"Compartir ubicacion" -> copiá las coordenadas) antes de arrancar, NO la
calcules a ojo sobre el mapa: unos metros de error ahi mueven el radar entero.
Si te movés durante la operacion, volvé a correr con las coordenadas nuevas.
--acc es tu propio margen de error (m) y se dibuja como circulo punteado en
el radar: mejor admitirlo que mostrar un pin falsamente exacto.
"""
import argparse
import json
import time
import urllib.request

import mapa  # reutiliza cargar() — misma logica de prioridad que el tablero

FRESCO = 60  # seg: solo reportar dispositivos vistos hace poco


def post(server, key, payload):
    req = urllib.request.Request(
        server.rstrip("/") + "/api/report",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Key": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status
    except Exception as e:  # red inestable en campo: no morir, seguir intentando
        return f"err:{e}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--server", required=True)
    p.add_argument("--key", default="")
    p.add_argument("--node", required=True, help="nombre del nodo (ej: alfa)")
    p.add_argument("--lat", type=float, help="latitud del nodo (GPS real, no a ojo)")
    p.add_argument("--lon", type=float, help="longitud del nodo (GPS real, no a ojo)")
    p.add_argument("--acc", type=float, default=15,
                    help="margen de error en metros de tu --lat/--lon (default 15m)")
    p.add_argument("--label", default="", help="nombre visible del equipo/nodo (ej: 'Equipo Alfa')")
    p.add_argument("--nota", default="", help="info libre para los demas equipos (sector, novedades)")
    p.add_argument("--wifi", default="rescate_log.csv")
    p.add_argument("--ble", default="ble_log.csv")
    p.add_argument("--interval", type=float, default=3)
    a = p.parse_args()

    if a.lat is None or a.lon is None:
        print("AVISO: sin --lat/--lon el nodo no aparece en el radar (solo en lista).")

    while True:
        now = time.time()
        dets = [
            {"mac": f["mac"], "rssi": f["rssi"], "source": f["fuente"],
             "cls": f["clase"], "label": f.get("etiqueta", "")}
            for f in mapa.cargar(a.wifi, a.ble)
            if now - f["ts"] < FRESCO
        ]
        st = post(a.server, a.key, {
            "node": a.node, "lat": a.lat, "lon": a.lon, "acc": a.acc, "detections": dets,
            "label": a.label, "note": a.nota,
            "caps": ["wifi-probe", "ble", "gps"],  # unica capa que ve probe requests (root+monitor)
        })
        print(f"{time.strftime('%H:%M:%S')}  {len(dets)} det -> {st}")
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
