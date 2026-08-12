<div align="center">

<img src="docs/logo.png" alt="HOPE SOS COLOMBIA" width="200">

# HOPE SOS COLOMBIA

### Herramienta libre de apoyo a la búsqueda de personas en estructuras colapsadas

Convierte celulares y laptops comunes en sensores para **reducir el área de búsqueda**
tras sismos y derrumbes.

[![Licencia: MIT](https://img.shields.io/badge/Licencia-MIT-4CFF8A?style=for-the-badge)](LICENSE)
[![Sin fines de lucro](https://img.shields.io/badge/Sin_fines_de_lucro-🕊️-2FE0DA?style=for-the-badge)](#-licencia-y-propósito)
[![Android](https://img.shields.io/badge/Android_6.0+-3DDC84?style=for-the-badge&logo=android&logoColor=white)](#-aplicación-android)
[![Sin dependencias](https://img.shields.io/badge/Dependencias-0-F4551E?style=for-the-badge)](#-servidor--mapa-compartido)

<img src="docs/mapa.png" alt="Mapa compartido en vivo" width="100%">

<sub>Mapa compartido: tres equipos detectando el mismo dispositivo, marcas de campo
y áreas de peligro — todo en vivo</sub>

</div>

---

## ⚠️ LEA ESTO PRIMERO

> **Detecta aparatos, no personas.**

Una persona **sin dispositivos**, con la **batería agotada**, con el aparato
**apagado** o **separada de sus cosas** durante el colapso es **invisible** para
esta herramienta.

**La ausencia de detecciones NUNCA debe usarse para descartar un sector.**

Es un **apoyo** a perros de búsqueda, detectores acústicos, cámaras térmicas y
equipos USAR — **nunca un reemplazo**. Reporte coordenadas, no conclusiones.
Coordine siempre con Bomberos, Cruz Roja, Defensa Civil y la UNGRD.

**Qué hace bien:** reduce el área. Convierte un derrumbe de 50 m en un punto de
5 m. En las primeras 72 horas, eso es tiempo ganado. Nada más, y nada menos.

---

## 📖 Tabla de contenidos

- [Cómo funciona](#-cómo-funciona)
- [Qué detecta](#-qué-detecta)
- [Aplicación Android](#-aplicación-android)
- [Nodo con laptop](#-nodo-con-laptop-detección-completa)
- [Servidor / mapa compartido](#-servidor--mapa-compartido)
- [Privacidad](#-privacidad)
- [Realidad de campo](#-realidad-de-campo)
- [Arquitectura](#-arquitectura)
- [Contribuir](#-contribuir)
- [Licencia](#-licencia-y-propósito)

---

## 🔍 Cómo funciona

Los celulares, relojes inteligentes y audífonos **emiten señales solos**, sin que
nadie los opere, incluso si su dueño está inconsciente. Esta herramienta escucha
esas señales y las ubica en un mapa compartido que todos los equipos ven en vivo.

```
Celulares (app Android)  ─┐
Laptops (modo monitor)   ─┼──►  Servidor  ──►  Mapa compartido en vivo
Navegadores (solo GPS)   ─┘
```

---

## 📡 Qué detecta

| Señal | Método | Alcance típico | Quién puede |
|---|---|---|---|
| Relojes, pulseras, audífonos | BLE pasivo | 5–20 m | Celular y laptop |
| Celulares pidiendo auxilio | SSID `SOS-*` | 10–30 m | Celular y laptop |
| Golpeteo rítmico en paredes | Micrófono + patrón | Contacto acústico | Celular |
| Teléfonos buscando red | 802.11 probe requests | 5–20 m | **Solo laptop** ⚠️ |

> ⚠️ **Ningún teléfono Android puede capturar probe requests.** Es una restricción
> de firmware, no de permisos: ni con root. Eso requiere una laptop con adaptador
> en modo monitor.

### Estimación de distancia

Modelo log-distance path loss (`TX = -45 dBm @ 1 m`, `N = 3.0`, calibrable).
**El RSSI es un gradiente, no una medida métrica** — sirve para "más cerca / más
lejos", no para "está a 4,2 m".

Cuando **3+ sensores** ven el mismo dispositivo se estima su posición por
multilateración (Gauss-Newton), mostrando el error RMS junto al resultado: la
incertidumbre se muestra, no se oculta.

---

## 📸 Cómo se ve

<div align="center">
<table>
<tr>
<td width="50%" align="center">
<img src="docs/mapa-movil.png" alt="Mapa en el celular" width="100%"><br>
<sub><b>Mapa en el celular</b><br>Público, sin clave. Cualquiera ve dónde se está buscando.</sub>
</td>
<td width="50%" align="center">
<img src="docs/instalacion.png" alt="Página de instalación" width="100%"><br>
<sub><b>Página de instalación</b><br>Explica qué hace, qué NO hace y cómo instalarla.</sub>
</td>
</tr>
</table>
</div>

---

## 📱 Aplicación Android

Sin root. Un solo botón. Funciona con la pantalla apagada.

**Compilar:**
```bash
cd apk && gradle assembleDebug
```
O usar el workflow de GitHub Actions incluido (`.github/workflows/build-apk.yml`).

**Configurar el servidor** en `apk/app/src/main/kotlin/com/hopesoscolombia/app/MainActivity.kt`:
```kotlin
const val SERVER = "https://tu-servidor.example"
const val KEY = "tu-clave-de-envio"   // solo permite POST /api/report
```

Incluye radar local (funciona sin internet), buffer de hasta 500 reportes cuando
no hay señal, y el mapa del equipo embebido.

---

## 💻 Nodo con laptop (detección completa)

Es la única capa que detecta **teléfonos buscando red**.

```bash
sudo bash preparar.sh          # instala deps y activa modo monitor (una vez)
```

Tres terminales:
```bash
sudo python3 rescate.py -i wlan0mon    # WiFi: teléfonos y balizas SOS
sudo python3 ble_rescate.py            # Bluetooth: wearables
python3 mapa.py                        # tablero unificado local
```

Para enviar al mapa compartido:
```bash
python3 reporter.py --server https://tu-servidor.example \
    --key TU_CLAVE --node alfa --lat <LAT> --lon <LON> --acc 8
```

### Protocolo de barrido

1. **Apaguen el WiFi de sus teléfonos** — es la causa #1 de falsos positivos.
   (o usen `--ignorar rescate_macs.txt` con las MAC del equipo)
2. **Caminen lento**, ~1 m cada 2 s, mirando el tablero
3. **Elijan el objetivo de mayor prioridad** y rastreen en cruz:
   `sudo python3 rescate.py -i wlan0mon --hunt AA:BB:CC:DD:EE:FF`
4. **Marquen el punto de señal máxima desde 3 direcciones** — la intersección es
   el punto de excavación
5. **Generen el reporte:** `python3 mapa.py --reporte`

### Calibración (mejora la precisión)

```bash
python3 calibrar.py campo.csv   # sin archivo, crea la plantilla
```
Con mediciones reales del terreno (RSSI a 1, 3, 5, 10, 15, 20, 30 m) ajusta el
modelo a la estructura local.

---

## 🗺️ Servidor / mapa compartido

Solo biblioteca estándar de Python. Sin dependencias.

```bash
KEY=clave_coordinador \
KEY_ENVIO=clave_de_envio \
PUBLICO=1 \
python3 server.py --port 8090
```

| Variable | Qué hace |
|---|---|
| `KEY` | Coordinador: ver, administrar, exportar historial |
| `KEY_ENVIO` | Solo `POST /api/report` — es la que va dentro del APK público |
| `PUBLICO=1` | Cualquiera puede ver el mapa y aportar, sin poder destruir |
| `RETENCION_DIAS` | Días de historial (10 por defecto) |
| `DB` | Ruta de la base SQLite |

**Funciones del mapa:** marcas de campo (auxilio, excavar, herido, peligro, agua,
vía bloqueada, sector despejado), perímetro del derrumbe, chat de terreno,
zonas activas, heatmap de probabilidad, historial exportable a CSV.

**Capacidad verificada:** 300 dispositivos + 30 navegadores simultáneos sin
errores, latencia mediana 2 ms, 0,02 MB/min de datos por usuario.

---

## 🔒 Privacidad

- Solo se capturan señales que los aparatos **emiten en abierto por diseño**
  (BLE advertising, beacons WiFi). Equivale a ver una placa en la vía pública.
- **No se accede** a mensajes, llamadas, fotos ni contenido de comunicaciones.
- **Los nombres propios se eliminan automáticamente:** `"Audífonos de Juan"` se
  almacena como `"Audífonos"`.
- Retención limitada con purga automática. Sin publicidad ni analítica.
- **Borre los registros al terminar la operación.**

---

## 🌍 Realidad de campo

- **Batería = reloj.** Un teléfono en ahorro emite 2–5 días; un wearable menos.
- **Modo avión / apagado / sin dispositivo** → invisible.
- **Hormigón con malla de acero atenúa fuerte.** Rango realista 5–20 m.
- **Ruido urbano:** curiosos y prensa saturan el espectro. Despejen el perímetro.
- **Mejor mejora por costo:** antena direccional 2.4 GHz (~25 USD). Convierte el
  gradiente en un rumbo — apuntar en vez de caminar en cruz.

---

## 🏗️ Arquitectura

| Archivo | Qué hace |
|---|---|
| `server.py` | Servidor del mapa compartido (stdlib + SQLite) |
| `dashboard.html` | Mapa en vivo: radar, marcas, chat, triangulación |
| `rescate.py` | Sniffer WiFi — probe requests y balizas SOS (root) |
| `ble_rescate.py` | Sniffer Bluetooth — wearables |
| `mapa.py` | Tablero local unificado + reporte HTML |
| `reporter.py` | Puente entre los sniffers y el servidor |
| `calibrar.py` | Ajusta el modelo de distancia con datos de campo |
| `simular.py` | ⚠️ Solo pruebas: datos falsos para ver el radar |
| `baliza.html` | Página preventiva: convertir el celular en baliza SOS |
| `instalar-apk.html` | Página de descarga de la app |
| `apk/` | Aplicación Android (Kotlin, sin dependencias de terceros) |

- **[`DESPLIEGUE.md`](DESPLIEGUE.md)** — cómo montar tu propia instancia
- [`DEVELOPMENT.md`](DEVELOPMENT.md) — documentación técnica y contrato de la API
- [`PROPUESTA-INSTITUCIONAL.md`](PROPUESTA-INSTITUCIONAL.md) — para presentar a entidades
- [`SECURITY.md`](SECURITY.md) — modelo de seguridad y cómo reportar fallas

---

## 🤝 Contribuir

Aportes bienvenidos, especialmente de:

- **Personal de rescate** — qué falta, qué sobra, qué no funciona en terreno
- **Mediciones de campo reales** para calibrar el modelo por tipo de estructura
- **Traducciones** a lenguas indígenas o de países vecinos
- **Auditoría de seguridad y privacidad**

### Principios del proyecto

1. **Nunca prometer lo que no hace.** Es preferible decepcionar en la
   documentación que en el escombro.
2. **La incertidumbre se muestra**, no se esconde tras un número redondo.
3. **Sin dependencias innecesarias.** En emergencia, cada librería es un punto
   de falla más.
4. **Funciona con lo que la gente ya tiene.** Sin hardware especializado.

---

## 🕊️ Licencia y propósito

Software libre bajo licencia [MIT](LICENSE). Uso, modificación y redistribución
libres, a perpetuidad.

**No se comercializa. No se cobra. No tiene publicidad. No se recauda dinero.**

Creado exclusivamente con fines de **ayuda humanitaria**.

> Si sirve, que se use. Si no sirve, que se descarte. Si sirve pero necesita
> cambios, el código está acá para que lo adapten.
>
> **Solo se pide una cosa: que nunca se use para descartar un sector de búsqueda.**
