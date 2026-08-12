#!/usr/bin/env python3
"""
CALIBRAR — Ajusta TX/N del modelo de propagacion con datos de campo reales.

El radar (dashboard.html) estima distancia desde RSSI con el modelo
log-distance path loss:  RSSI = TX - 10*N*log10(d).  Hoy TX=-45 y N=3.0 son
valores de libro para "celular generico". Con mediciones reales del terreno
(hormigon, escombro, la antena que uses) el ajuste mejora mucho.

Protocolo de campo (no duplica captura, usa lo que ya existe):
    1. Terminal aparte: sudo python3 rescate.py -i wlan0mon --hunt AA:BB:CC:DD:EE:FF
       Un companero camina con el celular objetivo. Vos mirás "RSSI actual".
    2. Marcá distancias conocidas (cinta metrica o pasos calibrados: 1, 3, 5,
       10, 15, 20, 30 m...). En cada parada esperá a que el RSSI se estabilice
       y anotá el valor que ves en pantalla.
    3. Cargá esos pares en un CSV (correr una vez sin archivo crea la plantilla):
           python3 calibrar.py campo.csv
    4. Completá campo.csv con tus mediciones y volvé a correr:
           python3 calibrar.py campo.csv
       Te da TX y N ajustados + la linea lista para pegar en dashboard.html.

Minimo 3 puntos, ideal 8-10 cubriendo todo el rango 1-30 m.
"""

import csv
import sys

PLANTILLA = "distancia_m,rssi\n# completá una fila por medicion, ej:\n# 1,-42\n# 5,-61\n# 15,-77\n"


def leer(path):
    filas = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            if not row.get("distancia_m") or row["distancia_m"].startswith("#"):
                continue
            filas.append((float(row["distancia_m"]), float(row["rssi"])))
    return filas


def ajustar(pares):
    """Regresion lineal y = a + b*x sobre x=log10(d), y=rssi. TX=a, N=-b/10."""
    import math
    xs = [math.log10(max(d, 1)) for d, _ in pares]
    ys = [r for _, r in pares]
    n = len(xs)
    sx, sy = sum(xs), sum(ys)
    sxx = sum(x * x for x in xs)
    sxy = sum(x * y for x, y in zip(xs, ys))
    b = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    a = (sy - b * sx) / n
    y_media = sy / n
    ss_tot = sum((y - y_media) ** 2 for y in ys)
    ss_res = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1 - ss_res / ss_tot if ss_tot else 1.0
    return {"TX": a, "N": -b / 10, "r2": r2, "n": n}


def main():
    if len(sys.argv) != 2:
        sys.exit("Uso: python3 calibrar.py campo.csv")
    path = sys.argv[1]

    try:
        pares = leer(path)
    except FileNotFoundError:
        with open(path, "w") as f:
            f.write(PLANTILLA)
        sys.exit(f"No existía {path} — creé la plantilla. Completala en el terreno y volvé a correr.")

    if len(pares) < 3:
        sys.exit(f"Necesito al menos 3 mediciones, hay {len(pares)}. Completá {path}.")

    r = ajustar(pares)
    print(f"Mediciones usadas: {r['n']}   R² del ajuste: {r['r2']:.3f}")
    if r["r2"] < 0.7:
        print("⚠️  R² bajo: mucho ruido o pocas mediciones. El rango sirve, la precisión no tanto.")
    print(f"\nTX = {r['TX']:.1f}\nN  = {r['N']:.2f}\n")
    print("Pegar en dashboard.html (reemplaza la línea del modelo físico):")
    print(f'  const TX = {r["TX"]:.1f};')
    print(f'  let N = {r["N"]:.2f};')
    print(f'  <input id="nSlider" type="range" min="2" max="4" step="0.1" value="{r["N"]:.1f}">')


def _selftest():
    """Modelo sintetico TX=-40,N=2.5 sin ruido: el ajuste debe recuperarlo exacto."""
    import math
    TX, N = -40.0, 2.5
    pares = [(d, TX - 10 * N * math.log10(d)) for d in (1, 2, 5, 10, 20, 30)]
    r = ajustar(pares)
    assert abs(r["TX"] - TX) < 1e-6, r
    assert abs(r["N"] - N) < 1e-6, r
    assert r["r2"] > 0.999, r
    print("selftest OK")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--selftest":
        _selftest()
    else:
        main()
