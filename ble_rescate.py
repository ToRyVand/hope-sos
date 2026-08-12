#!/usr/bin/env python3
"""
BLE-RESCATE — Localizador por Bluetooth para busqueda en escombros.

Escucha el 'advertising' BLE que emiten SOLOS y sin parar los dispositivos que
la gente lleva puestos: smartwatch, auriculares, pulseras. Una victima
inconsciente NO puede operar su telefono, pero su reloj sigue gritando.

No requiere que la persona haga nada. No requiere modo monitor.
Complementa a rescate.py (WiFi). Corré los dos a la vez si podés.

Uso:
    sudo python3 ble_rescate.py
    sudo python3 ble_rescate.py --hunt AA:BB:CC:DD:EE:FF
"""

import argparse
import asyncio
import csv
import time
from datetime import datetime, timezone

try:
    from bleak import BleakScanner
except ImportError:
    raise SystemExit("Falta bleak.  Instalar con:  pip install bleak")

RSSI_MIN, RSSI_MAX = -100, -30

# Prefijos OUI de wearables comunes: se llevan puestos = pegados al cuerpo.
# ponytail: lista corta a mano; ampliar si el sitio tiene otras marcas.
WEARABLES = {
    "Apple", "Samsung", "Garmin", "Fitbit", "Huawei", "Xiaomi",
    "Amazfit", "Polar", "Sony", "Bose", "JBL", "Jabra",
}


def barra(rssi, ancho=34):
    frac = (rssi - RSSI_MIN) / (RSSI_MAX - RSSI_MIN)
    lleno = max(0, min(ancho, round(frac * ancho)))
    return "#" * lleno + "." * (ancho - lleno)


def es_wearable(nombre, fabricante):
    texto = f"{nombre or ''} {fabricante or ''}"
    return any(w.lower() in texto.lower() for w in WEARABLES)


class Rastreador:
    def __init__(self, log_path, hunt):
        self.disp = {}
        self.hunt = hunt.lower() if hunt else None
        self.log = open(log_path, "a", newline="", buffering=1)
        self.csv = csv.writer(self.log)
        if self.log.tell() == 0:
            self.csv.writerow(["utc", "mac", "rssi", "nombre", "fabricante", "wearable"])

    def detectar(self, device, adv):
        mac = device.address
        rssi = adv.rssi
        nombre = adv.local_name or ""
        fab = ""
        if adv.manufacturer_data:
            fab = _fabricante(next(iter(adv.manufacturer_data)))
        wear = es_wearable(nombre, fab)

        ahora = time.time()
        d = self.disp.get(mac)
        if d is None:
            d = self.disp[mac] = {"rssi": rssi, "max": rssi, "n": 0}
        d.update(rssi=rssi, max=max(d["max"], rssi), visto=ahora,
                 nombre=nombre, fab=fab, wear=wear)
        d["n"] += 1

        self.csv.writerow([
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            mac, rssi, nombre, fab, int(wear),
        ])

    def pantalla(self):
        ahora = time.time()
        items = sorted(  # wearables primero, despues por señal
            self.disp.items(),
            key=lambda kv: (kv[1].get("wear", False), kv[1]["rssi"]), reverse=True,
        )
        print("\033[H\033[J", end="")

        if self.hunt:
            d = dict(items).get(self.hunt)
            print(f"  >>> RASTREO DIRIGIDO BLE — {self.hunt}\n")
            if not d:
                print("  Sin señal todavia. Movete y esperá.")
            else:
                print(f"  RSSI actual : {d['rssi']:>4} dBm  [{barra(d['rssi'])}]")
                print(f"  RSSI maximo : {d['max']:>4} dBm  [{barra(d['max'])}]")
                print(f"  Nombre: {d.get('nombre') or '(sin nombre)'}   {d.get('fab','')}")
                print(f"  Ultimo visto: hace {ahora - d['visto']:.1f} s   Paquetes: {d['n']}")
                print("\n  Caminá lento. Mas alto = mas cerca. Marcá el maximo.")
            return

        print(f"  BLE-RESCATE   {len(items)} dispositivos   {datetime.now():%H:%M:%S}\n")
        print(f"  {'MAC':<19}{'RSSI':>5}{'MAX':>5}{'AGE':>6}  SEÑAL")
        print("  " + "-" * 72)
        for mac, d in items[:20]:
            marca = "*" if d.get("wear") else " "
            print(f"  {mac}{marca}{d['rssi']:>5}{d['max']:>5}"
                  f"{ahora - d['visto']:>5.0f}s  {barra(d['rssi'])}")
            etiqueta = d.get("nombre") or d.get("fab") or ""
            if etiqueta:
                print(f"  {'':>19}{etiqueta}")
        print("\n  * = wearable (reloj/auriculares) — se lleva puesto, pegado al cuerpo")
        print("  Log: ble_log.csv   Ctrl-C para salir")


def _fabricante(company_id):
    # Company IDs BLE mas frecuentes en wearables de consumo.
    return {0x004C: "Apple", 0x0075: "Samsung", 0x0087: "Garmin",
            0x02D0: "Xiaomi", 0x027D: "Huawei"}.get(company_id, f"0x{company_id:04X}")


async def main():
    p = argparse.ArgumentParser(description="Localizador BLE para busqueda en escombros")
    p.add_argument("--hunt", help="MAC a rastrear en modo dirigido")
    p.add_argument("--log", default="ble_log.csv")
    args = p.parse_args()

    r = Rastreador(args.log, args.hunt)
    async with BleakScanner(r.detectar, scanning_mode="active"):
        print("Escaneando BLE...  Ctrl-C para salir")
        try:
            while True:
                await asyncio.sleep(1)
                r.pantalla()
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
    print(f"\nLog guardado en {args.log}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
