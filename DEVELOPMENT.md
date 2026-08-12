# HOPE SOS COLOMBIA — Guía técnica de desarrollo

> Para quien siga construyendo (humano o sesión Claude). El **estado actual** y
> las URLs/keys están en [STATUS.md](STATUS.md). Esto es el **cómo**: contratos,
> schemas, puntos de extensión y el camino del APK.

## Principio rector

Una sola verdad física gobierna toda la arquitectura:

> **Capturar señal cruda (WiFi monitor mode, probe requests) necesita root + driver.
> El navegador y un APK sin root NO pueden. Por eso la captura está distribuida por
> capacidad de hardware, y el servidor solo AGREGA y MUESTRA.**

Cualquier feature nueva se ubica según qué hardware necesita. No muevas captura al
navegador: es imposible, no un bug.

**Lo único que el navegador SÍ puede aportar: GPS** (API Geolocation, universal).
Eso habilita la **capa testigo**: cada teléfono que abre el board y toca "Aportar mi
ubicación" se convierte en un nodo `nav-*` con lat/lon en el radar. No detecta
dispositivos — pero coordina equipos en vivo (quién está dónde + qué detecta cada
sensor, todo en una vista). Ver sección "Capa testigo" abajo.

## Contrato de la API (el único acoplamiento entre capas)

Todo se comunica por HTTP contra `server.py`. Si respetás este contrato, cualquier
sensor nuevo (APK, ESP32, otro script) se enchufa sin tocar el resto.

### `POST /api/report`  — un sensor envía su estado
Header obligatorio: `X-Key: <KEY>`
```json
{
  "node": "alfa",                 // id único del sensor (<=40 chars)
  "lat": 3.4516, "lon": -76.5320, // GPS del sensor (opcional; sin esto no va al radar)
  "acc": 7,                       // precisión del fix en metros (opcional; radio de incertidumbre)
  "label": "Equipo Alfa",         // nombre visible del nodo (opcional, <=40 chars; si falta se ve el "node" crudo)
  "note": "Cubrimos el sector norte, batería al 40%",  // info libre para los demás (opcional, <=280 chars)
  "caps": ["wifi-probe", "ble", "gps"],  // que puede DETECTAR este nodo (opcional, ver tabla abajo)
  "detections": [
    {
      "mac":   "AA:BB:CC:DD:EE:FF",  // id del dispositivo detectado
      "rssi":  -62,                  // int, dBm (más alto = más cerca)
      "source":"wifi",               // wifi | ble | ble-web | <lo que sea>
      "cls":   "BALIZA SOS",         // clase → prioridad y color (ver abajo)
      "label": "SOS-JUAN-2PERS"      // SSID / nombre / marca (opcional)
    }
  ]
}
```
El server guarda por `node`, con timestamp. Un nuevo POST del mismo `node`
**reemplaza** su set anterior (no acumula). TTL 120 s sin reportar → el nodo desaparece.

**`label`/`note` (2026-08-11):** cada nodo puede personalizar cómo se ve en el radar
de los demás. `label` reemplaza el `id` crudo en la etiqueta del canvas y el popup;
`note` es texto libre (batería, sector cubierto, novedades) que se muestra en el
popup con un borde ámbar. Ambos opcionales, sin ellos el comportamiento es igual
al de antes. En el navegador: botón "✏️ Mi nombre" → dos `prompt()`, guardado en
`localStorage` junto al `nodeId`. En `reporter.py`: `--label`/`--nota`.

**`caps` (2026-08-11):** cada nodo declara qué puede DETECTAR de verdad, para que la
diferencia de capacidad física entre capas sea un dato rastreable, no solo texto fijo
en la leyenda. Viaja en `/api/report`, se guarda tal cual, se muestra en el popup del
nodo (`nodePopup()` → "Puede ver: …") y hay una explicación general en `#legend`.

| `caps` value | Quién lo manda | Significa |
|---|---|---|
| `wifi-probe` | `reporter.py` (laptop) | Ve teléfonos buscando red — único que puede |
| `ble` | `reporter.py`, APK | Wearables por Bluetooth pasivo |
| `wifi-ap` | APK | APs/balizas SOS por WiFi (sin monitor mode) |
| `ble-web` | navegador (flag experimental) | Wearables vía Web Bluetooth |
| `gps` | todos | Comparte posición (no implica detección) |

**Clase `GOLPETEO` (2026-08-11):** la APK detecta patrones rítmicos de golpes por
micrófono (protocolo "tap and listen" de USAR). Rank **4 — arriba de SOS**, porque
es evidencia de alguien señalando activamente. Implementación en `ScanService.kt`
(`startTapDetector`/`evaluateTapPattern`): `AudioRecord` 16kHz, energía RMS por
ventana de 20ms, **detección por flanco** (silencio→pico) con piso de ruido
adaptativo — no por nivel, porque ruido sostenido (lluvia, generador) se queda
arriba del umbral y generaría trenes de golpes falsos. Valida ritmo: ≥3 golpes,
intervalos 150ms–2.5s, desviación <50% del promedio, cooldown 10s.
**Experimental**: falsos positivos posibles, avisado explícitamente en la app y en
la leyenda del board. Nunca es confirmación.

**Campo `hz` (2026-08-11):** cada detección `GOLPETEO` incluye la frecuencia
dominante medida por **zero-crossing rate** (`dominantHz()`): cuenta los cruces por
cero de la onda en la ventana. Equivale a la frecuencia fundamental para un sonido
con un tono dominante y cuesta O(n) sumas — una FFT daría lo mismo acá y gastaría
mucha más batería, que en campo importa.

**La APK mide crudo, el board interpreta** (decisión de diseño): la app manda el Hz
y nada más; `sonidoTipo()` en `dashboard.html` traduce a lenguaje humano. Así el
triage lo hace quien mira el board, con el contexto que la app no tiene.

| Hz | Interpretación mostrada |
|---|---|
| < 500 | grave — compatible con golpe en concreto o tubería |
| 500–1200 | medio — compatible con voz humana o grito |
| 1200–4000 | agudo — compatible con grito agudo o chillido de animal |
| > 4000 | muy agudo — probablemente ruido metálico o interferencia |

Los rangos se solapan a propósito en el texto ("compatible con", no "es"): un grito
agudo y un chillido animal comparten banda. **No detecta susurros** — muy baja
energía, se pierde bajo el ruido ambiente y no atraviesa escombro; eso requiere
micrófonos de contacto y geófonos profesionales.

Opcional — sin `caps` el nodo simplemente no muestra esa línea en el popup, no rompe nada.

### `GET /api/feed?key=<KEY>`  — estado para el radar
Devuelve `{ "now": epoch, "total": n, "nodes": [ {id, lat, lon, acc, age, dets:[...]} ] }`.

**Filtros opcionales (2026-08-11).** Sin ellos la respuesta es idéntica a antes.
El server **siempre guarda todo** — esto es solo lo que cada cliente *descarga*:

| Parámetro | Efecto |
|---|---|
| `?bbox=lat1,lon1,lat2,lon2` | Solo nodos dentro del área. Los que no tienen GPS se incluyen siempre (no se pueden ubicar, pero existen). |
| `?since=<epoch>` | Solo nodos que reportaron después. Agrega `ids` con el set vigente completo para que el cliente purgue. |
| `total` (siempre) | Cuántos nodos hay en TODO el país, aunque no se manden todos. |

Un parámetro malformado se ignora y devuelve todo (nunca falla). Respuestas > 1KB
se comprimen con gzip si el cliente manda `Accept-Encoding: gzip`.

**Por qué:** con 300 nodos el feed pesaba 243 KB y cada navegador lo bajaba cada 2s
= 7,1 MB/min por rescatista. Con varias ciudades afectadas a la vez, quien busca en
Cali no necesita los nodos de Medellín. Medido: **243 KB → 0,8 KB** (355× menos).
En emergencia los datos móviles son un recurso escaso y la red está saturada.

**En el cliente:** `nodeCache` acumula los nodos y guarda `_t` (instante real del
último reporte = `now - age`) en vez de `age`. Así la edad se recalcula en cada
render y los nodos que no cambiaron no quedan congelados como "recién vistos".
Sin `ids` en la respuesta (modo completo) el cache se reemplaza entero.

### `POST /api/chat`  — un mensaje de terreno (chat live)
Header obligatorio: `X-Key: <KEY>`
```json
{
  "node": "nav-ab12cd34",          // id de quien escribe (<=40 chars)
  "msg":  "[SEÑAL] señal fuerte en la esquina",   // texto (<=500 chars)
  "lat":  3.4516, "lon": -76.5320, // GPS del autor (opcional; sin esto no hay pin)
  "acc":  8                        // precisión del fix en metros (opcional; círculo de error)
}
```
El server guarda con id secuencial y timestamp. Cap `CHAT_MAX` (200) en memoria:
se descartan los más viejos. **No tiene TTL** (a diferencia de los nodos): el chat
vive toda la operación. Los mensajes con lat/lon se dibujan como **pines ámbar**
en el radar del dashboard, con su círculo de precisión si traen `acc`.

### `GET /api/chat?key=<KEY>&after=<id>`  — mensajes nuevos (incremental)
Devuelve `{ "now": epoch, "messages": [ {id, node, msg, lat, lon, acc, t} ] }` con
`solo` los de `id > after`. El dashboard polla cada 3 s. Sin `after` devuelve todos.

### `POST /api/zone`  — coordinador define el perímetro del derrumbe
Header obligatorio: `X-Key: <KEY>`. Body: `{"points": [[lat,lon], ...]}` (máx 100
vértices). **Compartido**: no es local del navegador — todos los que ven el board
ven el mismo perímetro. Reemplaza el polígono anterior entero (no acumula).

### `GET /api/zone?key=<KEY>`  — perímetro actual
Devuelve `{"points": [...], "t": epoch}`. El dashboard lo polla cada 5s (más lento
que `/api/feed`: cambia poco). Usado para la geocerca de candidatos prioritarios
(ver sección de Triangulación más abajo) — un dispositivo triangulado **adentro**
del polígono y **quieto** ≥90s se resalta como candidato de mayor prioridad visual.

### `GET /?key=<KEY>`  — sirve `dashboard.html`
Los assets estáticos (`/lib/*`) se sirven **sin key** (son libs de terceros, no
llevan datos del board). Anti path-traversal: el archivo debe resolver dentro de
`lib/`. Endpoints:
- `/lib/leaflet.js` · `/lib/leaflet.css` · `/lib/images/*` — **Leaflet 1.9.4 servido
  LOCAL (sin CDN)**: el board no depende de un CDN de terceros durante la operación.

**Clasificación (`cls`) → prioridad.** El radar y la lista rankean por keyword
(case-insensitive), no por valor exacto — así cualquier sensor puede mandar su propia
etiqueta y el board la ubica:

| Contiene | Prioridad | Color | Significado |
|---|---|---|---|
| `SOS` | 3 (máx) | rojo | baliza manual — persona consciente |
| `WEAR` | 2 | ámbar | wearable — puesto en el cuerpo |
| `TELE`/`PHONE`/`PROBE` | 1 | cyan | teléfono buscando red |
| (otro) | 0 | gris | contexto |

Definido en dos lugares que deben quedar consistentes: `klass()`/`rank()` en
`dashboard.html` y `prioridad()` en `mapa.py`. Si agregás una clase, tocá ambos.

## Modelo físico RSSI → distancia (tunable, vive en el cliente)

`dashboard.html`: `d = 10^((TX - rssi) / (10·N))`, con `TX=-45 dBm` (a 1 m) y `N`
(exponente de atenuación) en un **slider 2.0–4.0**. Es una estimación GRUESA: sirve
para dibujar anillos "más cerca/más lejos", no para GPS. El slider es la perilla de
calibración de campo — hormigón denso sube `N`. **No lo elimines pretendiendo precisión.**
Donde se cruzan anillos de varios nodos = zona probable (así se reduce el área).

## Capa testigo (navegador, sin instalar)

`dashboard.html` deja que cualquier teléfono aporte su GPS al board, sin instalar nada:

- Botón "📡 Aportar mi ubicación" → `watchPosition` continuo + `POST /api/report`
  cada ~5 s con `detections:[]`. El server ya lo soporta (contrato intacto).
  **Precisión:** `enableHighAccuracy:true` + `maximumAge:0` (fix fresco, nunca
  cacheado) + `timeout:15000`. El botón muestra la precisión en vivo: "📡 GPS ±8m".
- **`acc` = radio de incertidumbre (metros).** El board dibuja un **círculo punteado**
  de error alrededor de cada testigo, del observador y de cada pin de chat con GPS.
  La etiqueta del nodo incluye `±Xm` (`testigo nav-xxx ±8m (12s)`) y los mensajes
  muestran `📍GPS ±8m`. Mostrar la incertidumbre ES el dato: en búsqueda y rescate,
  un punto sin círculo de error invita a conclusiones falsas. Física: el navegador
  da GPS de 3–15 m en celular con cielo despejado; en desktop el fix WiFi es de
  20–500 m (el círculo lo hace visible). No prometer exactitud centimétrica (eso es
  hardware GNSS/RTK, no un navegador).
- **Convención de id:** los testigos usan `node: "nav-" + <id estable en localStorage>`
  (`hope.node`). El radar los dibuja como **círculo verde**; los sensores (laptop root)
  como **triángulo blanco**. La distinción es client-side por prefijo — no tocar el contrato.
- TTL 120 s aplica igual: cerrás la pestaña, desaparecés del radar en 2 min.
- Cadencia de POST 5 s (guard `lastPush`) para no saturar con muchos testigos.
- El botón "Sensor BLE" (`requestLEScan`) es **casi siempre inútil**: requiere flag
  experimental (`chrome://flags/#enable-experimental-web-platform-features`) y en
  iOS Web Bluetooth no existe. Se auto-deshabilita con label honesto. Para detección
  masiva real: laptop root (ya existe) o el APK (pendiente).

**Chat de terreno:** `dashboard.html` trae un chat live (tabs en el sidebar; en
móvil un FAB 💬 abre el mismo panel a pantalla completa). Cada mensaje con GPS se
marca como **pin ámbar** en el mapa — la info de terreno se superpone a la
geografía. Botón "📞 Entidades": overlay con teléfonos tappables (`tel:`) de las
entidades de apoyo (123 · 119 · 132 · 144 · 112 · UNGRD). Verificar números locales
al inicio de cada operación.

## Mapa + radar superpuestos (vista híbrida)

`dashboard.html` combina **mapa real (Leaflet + OpenStreetMap)** con el **radar de
canvas encima** — las dos herramientas a la vez:

- `#mapWrap` contiene el mapa (`#map`) y el canvas (`#radar`) en `position:absolute;
  inset:0`, con el canvas **encima** (z-index 500) y `pointer-events:none` → el
  pan/zoom del mapa funciona a través del radar.
- **La proyección la da Leaflet** (`map.latLngToContainerPoint`): lat/lon → px del
  viewport. `mToPx()` convierte metros a px con Web Mercator real
  (`156543.03392·cos(lat)/2^zoom`). Se ELIMINÓ la proyección plana manual
  (`meters()`, `niceStep()`, `maxExt`) — el cruce de anillos, nodos, círculos de
  precisión y pines ahora viven sobre la geografía real.
- `map.on("move zoom", render)` redibuja el radar al mover/zoomear (el radar SIGUE
  al mapa). `maybeFit()` auto-encuadra la operación:
  - **Nodo NUEVO con GPS** (no está en `knownNodes` — el mismo Set de los pings) →
    el mapa VA a él y encuadra su rango de radar: `fitBounds` de
    `±max(30 m, anillo máximo de sus detecciones)` con padding 60 y `maxZoom:20`.
    Resultado: zoom ~20, un anillo de 30 m ocupa ~200 px → el radar SE VE al
    conectar un sensor. Sin esto, el primer nodo caía en `setView(...,17)`
    (~1,19 m/px → anillo de 30 m = 25 px, invisible).
  - **Sin nodos nuevos** → fitBounds/fitKey como antes: refit **solo cuando cambia
    el conjunto de posiciones** (no pisa el pan/zoom manual del operador). El
    branch de focus setea `fitKey` para no re-encuadrar en el render siguiente.
- `#mapHint` (overlay "Esperando posición GPS…") se muestra sin datos y se oculta
  al llegar el primero.
- **GOTCHA crítico:** el canvas es un elemento **reemplazado** — con `width:auto`
  ignora los offsets de `inset` y usa su tamaño intrínseco (300×150). Por eso
  `#radar` lleva `width:100%;height:100%` explícitos. Sin eso, el radar dibuja en
  un cuadrado de 300×150 mientras el mapa ocupa todo.
- **z-index:** los controles de Leaflet viven en z 1000 → la UI propia va por
  encima: `#chatFab` 1001, `#chat.fab` 1002, `#entOverlay` 1100.
- Tiles de OSM (gratis, sin key, requiere internet — el board ya depende de la red
  para hablar con el server). Leaflet NO: viaja local en `lib/`.
- **Modo oscuro:** filtro CSS sobre los tiles (`invert(1) hue-rotate(180deg)`)
  en `.leaflet-tile-pane` — mismo proveedor, cero dependencias. Controles
  (`.leaflet-bar`), atribución y popups (`background:var(--surface)`) siguen la
  paleta oscura del tablero.
- **Zoom profundo (edificio derrumbado):** OSM nativo llega a z19; el mapa usa
  `maxZoom:21` + `maxNativeZoom:19` (upscale automático ~0.5–1 m/px en z20-21) y
  `zoomSnap:0.5` para zoom fino con rueda/pinch. `fitBounds` auto-encuadra con
  `maxZoom:20`.
- **Pulsos (pings):** al llegar un nodo/pin NUEVO con GPS (`knownNodes`/
  `knownPins`), el radar dibuja un arco expansivo de 1,5 s (verde nodo, ámbar
  pin) — el mapa "arroja" la ubicación recién recibida. Vida de 1,5 s, se
  autolimpia.
- **Popups interactivos:** `map.on("click")` hace hit-testing — nodos con
  `threshold=max(25 m, acc)` (el círculo de error manda), luego pines (25 m).
  El popup muestra id, edad, precisión y detecciones (nodo) o mensaje, autor y
  precisión (pin). Se cierra con clic en vacío o `Escape` (`openPop` rastreado;
  el `autoPan` de Leaflet mueve el mapa si queda abierto — por eso se cierra
  siempre antes de abrir otro).
- **Halos:** las etiquetas del canvas (testigos, "vos") llevan `strokeText` con
  `rgba(5,5,6,.85)` detrás → legibles sobre tiles claros; anillos de detección
  con `globalAlpha:.65`.

## Triangulación (multilateración por mínimos cuadrados)

`dashboard.html` estima la posición de un dispositivo cuando **la misma MAC es
vista por ≥3 nodos con GPS** — sin tocar el contrato del server:

- `estimados()` agrupa las detecciones por MAC (max RSSI por nodo) y llama a
  `triangulate()` con las vistas por ≥3 nodos.
- `triangulate(obs)`: **Gauss-Newton en metros locales** (lat0/lon0 promedio,
  coordenadas planas `x=(lon-lon0)·mp`, `y=(lat-lat0)·111320`; `mp` corregido por
  coseno de latitud). Minimiza `Σ(‖p-cᵢ‖-rᵢ)²` (LS sobre distancias, no sobre
  círculos), 12 iteraciones, tolerancia 0,5 m. Suficiente para radios < 100 m —
  no hace falta haversine.
- Las distancias vienen del mismo modelo físico `dist(rssi)` (TX=-45, N del
  slider) con clamp 1–100 m.
- **`err` = RMS residual = incertidumbre honesta.** Mide qué tan bien las
  observaciones coinciden entre sí. Datos consistentes → err ~0; ruido o
  geometría mala → err alto, visible en el círculo punteado. NO promete
  precisión que el RSSI no tiene.
- **Render:** diamante (rombo girado 45°) en la posición estimada, color de la
  clase (`klass(cls)`), círculo de error punteado (clamp 150 m) y etiqueta
  `MAC ±Xm` con halo.
- **Interacción:** clic en el diamante → popup "posición estimada por
  multilateración · ±Xm (RMS)" (hit-test con `threshold=max(25 m, err)`).
- **En vivo:** los estimados mueren con el TTL de los nodos (120 s) — si los
  sensores dejan de ver el dispositivo, el diamante desaparece solo.

**Límite operativo (importante):** `err` (RMS residual) mide consistencia entre
observaciones, NO el error de posición real. Si los 3 nodos comparten el mismo
sesgo (un obstáculo grande entre ellos y la víctima), el estimado puede quedar
corrido con `err` bajo. Con 3 observaciones y ruido de +5 dBm en una, el mínimo
LS se corre ~20 m (física, no bug — verificado numéricamente). El diamante
**reduce el área de búsqueda**, no es GPS. Documentado para no vender precisión
falsa.

### Geocerca + estacionariedad (candidatos prioritarios)

No hay señal única que diferencie "dispositivo bajo escombros" de "persona
buscando afuera" — es una heurística combinada, probabilística, la decisión
final la toma la persona:

- **Perímetro** (`zone.points`, vía `/api/zone`, ver contrato arriba): el
  coordinador dibuja el polígono real del derrumbe. `inPolygon(lat,lon,poly)`
  es ray-casting clásico, sin librería.
- **Estacionariedad** (`dwellHist`, cliente, por MAC): guarda `{lat,lon,since}`
  del último estimado. Si el nuevo estimado se movió más de `max(err, 8m)` desde
  ahí, resetea `since = ahora`. `dwellMs = ahora - since`. Umbral
  `STATIONARY_MS = 90000` (90s) — hardcodeado, no hay UI para tunearlo aún.
- **Candidato** = triangulado AND adentro del polígono AND `dwellMs >=
  STATIONARY_MS`. Render: pulso rojo expansivo (`performance.now()` mod 900ms)
  sobre el diamante + prefijo 🎯 en la etiqueta + badge `#zoneBadge` con el
  conteo. Sin perímetro definido (`zone.points.length < 3`), el comportamiento
  es idéntico al de antes — la feature es estrictamente opt-in.
- **Por qué stdlib/sin plugin de dibujo:** Leaflet.draw es una dependencia
  extra para un caso de uso muy chico (click → vértice → guardar). El toolbar
  (`#zoneToolbar`) + `map.on("click", ...)` interceptando cuando `drawingZone`
  es true alcanza y no agrega peso.

## Puntos de extensión (por orden de valor)

1. **APK Android** — ver sección dedicada abajo. Mayor impacto.
2. **Persistencia / historial.** Hoy `nodes` y `msgs` son estructuras en memoria
   (YAGNI cumplido). Para historial y reanálisis: reemplazar por SQLite (stdlib) —
   tabla `(t, node, mac, rssi, source, cls, lat, lon)` + tabla `chat (t, node, msg, lat, lon)`.
   `/api/feed` y `/api/chat` siguen devolviendo lo reciente; agregar `/api/history` para export.
3. **Heatmap de probabilidad** sobre el canvas (grilla, sumar gaussianas por anillo).
4. **Antena direccional → bearing.** Si el sensor reporta `heading`, dibujar cono en
   vez de anillo. Reduce muchísimo la incertidumbre.
5. **Nuevos sensores** (ESP32, SDR): cualquier cosa que hable el contrato `/api/report`.

## Capa APK Android — construida (2026-08-11)

**Fuentes investigadas antes de escribir código** (research, no vendoreo de código):
[MKme/ResQ](https://github.com/MKme/ResQ) (ESP32/ESP8266 en modo promiscuo — prueba
de que el modo monitor SÍ existe en firmware de microcontrolador, NO en Android;
pendiente separado, no es parte de la APK), Nordic `Android-BLE-Library`,
`AltBeacon/android-beacon-library`, `pwittchen/ReactiveWiFi`. Decisión: **cero
dependencias de terceros** — `BluetoothLeScanner`, `WifiManager`, `LocationManager`
nativos de Android alcanzan para un scan pasivo (no hace falta gestión de conexión
GATT, que es donde esas libs aportan valor real).

**Qué puede (sin root), confirmado y implementado:**
- `BluetoothLeScanner.startScan()` → BLE pasivo (wearables: heurística de nombre/fabricante,
  mismo criterio que `ble_rescate.py` — `WEARABLE_HINTS`). `cls:"WEARABLE"`.
- `WifiManager.scanResults` → solo APs con SSID que empieza con `SOS` (balizas manuales,
  mismo criterio que `rescate.py`/`baliza.html`). `cls:"SOS"`. Los demás APs (routers de
  vecinos) se descartan — son ruido, no señal de rescate.
- `LocationManager` (nativo, sin Play Services) → GPS, cada 2s.
- Todo junto → `POST /api/report` cada 3s, `node = "apk-" + ANDROID_ID`, header `X-Key`.

**Qué NO puede (límite físico de Android, no de esta app):** probe requests, modo
monitor, tramas 802.11 crudas. Siguen viviendo solo en la laptop con `rescate.py`.

**UI: un solo botón** (pedido explícito del usuario) — "Activar/Desactivar monitoreo".
Server y KEY del board de producción **hardcodeados** en `MainActivity` (mismo
criterio que el `KEY` hardcodeado en `dashboard.html`), no hay pantalla de config.

**Estructura** (`apk/`):
```
apk/
├── settings.gradle, build.gradle, gradle.properties
└── app/
    ├── build.gradle              (AGP 8.5.2, Kotlin 1.9.24, compileSdk 34, minSdk 26)
    └── src/main/
        ├── AndroidManifest.xml   (permisos + foreground service type location|connectedDevice)
        ├── kotlin/.../MainActivity.kt   (1 Activity, 1 botón, pide permisos)
        └── kotlin/.../ScanService.kt    (foreground service: BLE+WiFi+GPS -> POST)
```
Sin `gradle-wrapper.jar` commiteado (no hay forma de generarlo/verificarlo sin
Gradle local) — la CI instala Gradle directo vía `gradle/actions/setup-gradle`.

**Bugs reales encontrados en revisión manual (no hay Java/Kotlin/SDK en esta sesión,
no se pudo compilar):**
1. `LocationListener { lambda }` (conversión SAM de Kotlin) — esa interfaz solo tiene
   métodos `default` desde API 30. Con `minSdk 26`, crashea con `AbstractMethodError`
   en Android 8/9 apenas el sistema llama `onProviderEnabled`. Corregido: clase anónima
   explícita con los 4 métodos.
2. `MainActivity.pollStatus()` se reprogramaba con `postDelayed` para siempre sin
   frenar en `onDestroy` — leak chico. Corregido con `removeCallbacksAndMessages`.

**Radar local (`RadarView.kt`, 2026-08-11):** custom `View` con `Canvas` nativo,
sin dependencias. Dibuja anillos de distancia + un punto por `Detection` (mac, cls,
rssi, distM, label). El ángulo de cada punto es `(mac.hashCode() and 0x7fffffff) %
360` — estable entre frames, agrupa visualmente, pero **no representa una dirección
real**: un teléfono sin antena direccional no puede saber de dónde viene la señal.
Mostrar un ángulo como si fuera real sería mentir con la misma precisión que el
resto del proyecto evita prometer con RSSI — por eso el aviso fijo en pantalla.
`ScanService.distOf(rssi)` replica el modelo TX=-45/N=3.0 de `dashboard.html` para
que la escala del radar local sea consistente con la del board.

**Verificado en dispositivo real (2026-08-11):** el usuario instaló la primera
versión, apareció en el feed de producción con GPS real (±6.8m) — confirmado que
el pipeline completo funciona, no solo en teoría. Sin verificar todavía: consumo de
batería en campo prolongado, comportamiento del foreground service con pantalla
apagada por horas.

**Build vía GitHub Actions** (`.github/workflows/build-apk.yml`): JDK 17 +
`android-actions/setup-android` + `gradle/actions/setup-gradle` (Gradle 8.7) →
`gradle assembleDebug` → sube el APK como artifact. **Debug, no release**: firmado
con la key de debug de AGP (instalable, no optimizado). Firma de release real
requiere generar un keystore + cargarlo como GitHub secret — decisión/acción
pendiente del usuario, no algo que se pueda fabricar a ciegas en esta sesión.

**Para hospedar en el VPS:** bajar el artifact de la Action, subir como
`hope-sos-colombia.apk` a `/home/ubuntu/projects/hopeboard/` (el dashboard ya lo
linkea, aunque el botón se sacó de la UI — el link directo del board sigue si se
quiere reactivar), servir con `file_server` de Caddy.

**⚠️ Decisión abierta con el usuario (seguridad), SIGUE PENDIENTE:** difundir un APK
sideload en desastre entrena a instalar APKs desde links → vector de malware/
suplantación. Sopesar contra dejar el navegador+BLE como vía sin instalación. Ver
el aviso equivalente en `README.md`. **No difundir el APK públicamente sin resolver
esto** — construirla no implica distribuirla.

## Testing

Sin frameworks (ponytail). Checks ejecutables:
- Server: levantar en puerto alto, `POST` un reporte, `GET /api/feed`, verificar 403 sin key. (Ver el script usado en la sesión: POST→feed→403→dashboard.)
- **Triangulación:** `rtk node /tmp/opencode/test_triang.js` — extrae `dist()`/`triangulate()` reales del `dashboard.html`, valida con datos sintéticos: triángulo consistente → estimado a <2 m y err ~0; +5 dBm de ruido en una obs → corrimiento ~20 m (física) con err honesto; <3 obs → null; geometría colineal inconsistente → err grande. Todo PASS.
- `mapa.py` / `ble_rescate.py`: self-checks inline ya validados (orden de prioridad, MAC aleatoria, wearable). Mantener el patrón: un check runnable por lógica no trivial.
- Antes de tocar Caddy: `caddy validate` SIEMPRE antes de `reload`. Reload no tumba la config viva si falla.

## Gotchas

- **Caddy en Docker** llega a servicios del host por el gateway `172.18.0.1` (no `127.0.0.1`). Patrón ya usado por ARK (`:18788`) y el board (`:8090`).
- **UFW**: puertos internos se abren solo para `172.18.0.0/16`, nunca al mundo. Caddy + KEY son la única puerta pública.
- **`docker compose` sin guión** en el VPS.
- **Privacidad**: las detecciones traen MACs y SSIDs de personas. La KEY gatea el board. Borrar logs/DB al terminar la operación.
- **reporter.py** debe correr en la misma carpeta que `mapa.py` (lo importa).
- El board reemplaza el set por `node` en cada POST: si un nodo deja de ver un device, desaparece al próximo POST (correcto para "en vivo").
- El chat **no tiene TTL** (a diferencia de los nodos): vive hasta reiniciar el server o superar `CHAT_MAX` (200, se descartan los más viejos). Si se reinicia, se pierde — por eso la persistencia SQLite es el siguiente paso.
- **`acc` no siempre viene**: un POST viejo o un sensor sin GPS lo omiten → `acc:null`. El contrato lo tolera; el dashboard solo dibuja círculo si `acc>0`. No exigir el campo, nunca romper por eso.
- **Clamp visual de `acc` a 150 m** en el render (para no volar la escala del radar con un fix WiFi de 500 m); el valor real sigue visible en la etiqueta `±Xm`.
- **`pollChat()` llama a `render()`**: el pin nuevo aparece en el radar al instante (y `maybeFit` reencuadra si cambió el conjunto). Sin esto, el mapa recién reaccionaba en el tick de `poll()` (hasta 2 s tarde), desconectado del mensaje que ya se veía en el chat.
- **Coordenadas del e2e: contenedor ≠ viewport.** `map.latLngToContainerPoint` devuelve px relativos al elemento `#map`; `page.mouse.click` usa px del viewport. Si el header/UI desplazan el mapa (acá 120 px), el clic aterriza fuera. SIEMPRE sumar el offset: `getBoundingClientRect()` del `#map` + punto del contenedor. (Causó un flake intermitente: a zoom alto el error de 120 px quedaba dentro del umbral de 25 m y pasaba "de casualidad"; con el pin en el borde, el clic caía en el header y no llegaba al mapa.)
- **`fitBounds` con `maxZoom` alto puede dejar el pin en el borde del viewport** (zoom 20 + puntos separados 70 m → el segundo punto queda pegado al margen). Para tests de clic, no asumir "el pin está cerca del centro": computar su punto real con `latLngToContainerPoint` y esperar a que el mapa se estabilice (centro/zoom idénticos en dos muestras, ~250 ms) antes de clicar — un timeout fijo corre contra el tick de 2 s de `poll()`.

## Referencias

- Acceso/infra del VPS: `../OVH-CLOUD/README.md` y `../OVH-CLOUD/vps.py`.
- Manual de campo (protocolo de barrido, capas): `README.md`.
- Estado, URLs, KEY, backups: `STATUS.md`.
