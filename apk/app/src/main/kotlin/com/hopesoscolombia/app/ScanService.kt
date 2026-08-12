package com.hopesoscolombia.app

import android.app.*
import android.bluetooth.BluetoothAdapter
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.provider.Settings
import androidx.core.app.NotificationCompat
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sqrt

/**
 * Reporter mas: BLE pasivo (wearables) + WiFi APs (balizas SOS, SSID empieza con "SOS")
 * + GPS -> POST /api/report cada REPORT_MS. Mismo contrato que reporter.py: no toca
 * el server. NO puede ver probe requests ni modo monitor (limite fisico de Android,
 * no de esta app) -- eso sigue viviendo solo en la laptop con rescate.py.
 */
class ScanService : Service() {
    companion object {
        const val CHANNEL_ID = "hope_scan"
        const val NOTIF_ID = 1
        const val REPORT_MS = 3000L
        const val WIFI_RESCAN_MS = 30000L
        const val EXTRA_SERVER = "server"
        const val EXTRA_KEY = "key"
        // marcas de wearables comunes (mismo criterio que ble_rescate.py: se llevan puestos)
        val WEARABLE_HINTS = listOf(
            "apple", "samsung", "garmin", "fitbit", "huawei", "xiaomi",
            "amazfit", "polar", "sony", "bose", "jbl", "jabra", "watch", "band"
        )
        @Volatile var running = false
        @Volatile var lastStatus = "Detenido."
        // estado granular para que MainActivity muestre que esta pasando de verdad,
        // no solo un string -- el usuario pidio poder ENTENDER que hace la app.
        @Volatile var bleCount = 0
        @Volatile var sosCount = 0
        @Volatile var gpsAcc: Float? = null
        @Volatile var lastHttpCode = 0
        @Volatile var lastSentAt = 0L
        @Volatile var detections: List<Detection> = emptyList()   // para el RadarView local
        // golpeteo (protocolo "tap and listen" de USAR): EXPERIMENTAL, muchos falsos
        // positivos posibles (pasos, escombro asentandose, lluvia). Nunca es confirmacion,
        // solo "hay algo para que un humano vaya a revisar" -- mismo criterio que el RSSI.
        @Volatile var tapPattern: String? = null
        @Volatile var tapDetectedAt = 0L
        @Volatile var tapHz = 0        // frecuencia dominante medida: dato crudo, lo clasifica el board
        const val TAP_MIN_MS = 150L      // menos que esto: rebote del mismo golpe, no cuenta
        const val TAP_MAX_MS = 2500L     // mas que esto: ya no es un ritmo deliberado
        const val TAP_WINDOW_MS = 8000L  // ventana donde buscar el patron
        const val TAP_COOLDOWN_MS = 10000L
        // mismo modelo log-distance path-loss que dashboard.html/calibrar.py (TX=-45, N=3.0)
        private const val TX = -45.0
        private const val N = 3.0
        fun distOf(rssi: Int): Double = Math.pow(10.0, (TX - rssi) / (10 * N)).coerceIn(1.0, 100.0)
    }

    private lateinit var server: String
    private lateinit var key: String
    private lateinit var nodeId: String
    private var bleAdapter: BluetoothAdapter? = null
    private val bleSeen = HashMap<String, Pair<Int, String>>()   // mac -> (rssi, nombre/fabricante)
    private var wifiSos = listOf<Pair<String, Int>>()            // (ssid, rssi) que empiezan con SOS
    private var lastLoc: Location? = null
    private var reportThread: Thread? = null
    private var wakeLock: android.os.PowerManager.WakeLock? = null
    @Volatile private var alive = false

    override fun onCreate() {
        super.onCreate()
        nodeId = "apk-" + Settings.Secure.getString(contentResolver, Settings.Secure.ANDROID_ID)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (alive) return START_STICKY
        server = intent?.getStringExtra(EXTRA_SERVER)?.trimEnd('/') ?: return START_NOT_STICKY
        key = intent.getStringExtra(EXTRA_KEY) ?: ""
        alive = true
        running = true
        startForeground(NOTIF_ID, buildNotification("Iniciando…"))
        // Sin WakeLock, Android suspende el CPU con la pantalla apagada y el celular
        // DEJA DE DETECTAR sin avisar. En campo el telefono va en el bolsillo con la
        // pantalla apagada: es exactamente el caso de uso principal.
        try {
            val pm = getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
            wakeLock = pm.newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK,
                                      "hope:scan").apply { acquire() }
        } catch (e: Exception) { }
        startBleScan()
        startWifiScan()
        startLocation()
        startTapDetector()
        startReportLoop()
        return START_STICKY
    }

    override fun onDestroy() {
        alive = false
        running = false
        bleCount = 0; sosCount = 0; gpsAcc = null; lastHttpCode = 0; detections = emptyList()
        tapPattern = null
        stopBleScan()
        stopWifiScan()
        stopLocation()
        stopTapDetector()
        reportThread?.interrupt()
        try { if (wakeLock?.isHeld == true) wakeLock?.release() } catch (e: Exception) {}
        wakeLock = null
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    // ---------------- BLE pasivo ----------------
    private val bleCallback = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            // el nombre BLE crudo a veces trae un byte nulo de terminador C colado
            // (visto en campo: "Xiaomi Band 9 Active 79F8" + NUL) -- se corta ahi
            val nombre = (result.scanRecord?.deviceName ?: result.device.name ?: "").substringBefore('\u0000')
            val texto = nombre.lowercase()
            // "samsung"/"sony" matchean tanto un reloj como un TV/parlante de esa marca --
            // visto en campo: "[TV] Samsung 8 Series" clasificado como wearable. Exclusion
            // explicita para los falsos positivos mas obvios (no exhaustivo, es heuristica).
            val esAparato = listOf("tv", "soundbar", "monitor", "fridge", "refrigerator").any { texto.contains(it) }
            if (!esAparato && WEARABLE_HINTS.any { texto.contains(it) }) {
                bleSeen[result.device.address] = Pair(result.rssi, nombre)
            }
        }
    }

    private fun startBleScan() {
        val mgr = getSystemService(Context.BLUETOOTH_SERVICE) as? android.bluetooth.BluetoothManager
        bleAdapter = mgr?.adapter
        val scanner = bleAdapter?.bluetoothLeScanner ?: return
        try { scanner.startScan(bleCallback) } catch (e: SecurityException) { /* permiso no otorgado aun */ }
    }

    private fun stopBleScan() {
        try { bleAdapter?.bluetoothLeScanner?.stopScan(bleCallback) } catch (e: SecurityException) {}
    }

    // ---------------- WiFi APs (solo balizas SOS) ----------------
    private lateinit var wifiManager: WifiManager
    private val wifiReceiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            try {
                wifiSos = wifiManager.scanResults
                    .filter { it.SSID?.uppercase()?.startsWith("SOS") == true }
                    .map { Pair(it.SSID, it.level) }
            } catch (e: SecurityException) {}
        }
    }
    private var wifiLoop: Thread? = null

    private fun startWifiScan() {
        wifiManager = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        registerReceiver(wifiReceiver, IntentFilter(WifiManager.SCAN_RESULTS_AVAILABLE_ACTION))
        wifiLoop = Thread {
            while (alive) {
                try { wifiManager.startScan() } catch (e: Exception) {}
                try { Thread.sleep(WIFI_RESCAN_MS) } catch (e: InterruptedException) { return@Thread }
            }
        }.apply { start() }
    }

    private fun stopWifiScan() {
        wifiLoop?.interrupt()
        try { unregisterReceiver(wifiReceiver) } catch (e: Exception) {}
    }

    // ---------------- GPS ----------------
    private lateinit var locationManager: LocationManager
    // OJO: NO usar SAM `LocationListener { }` -- esa interfaz solo tiene metodos
    // default desde API 30. Con minSdk 26, el lambda crashea (AbstractMethodError)
    // en Android 8/9 apenas el sistema llama onProviderEnabled/onStatusChanged.
    private val locationListener = object : LocationListener {
        override fun onLocationChanged(location: Location) { lastLoc = location }
        override fun onStatusChanged(provider: String?, status: Int, extras: android.os.Bundle?) {}
        override fun onProviderEnabled(provider: String) {}
        override fun onProviderDisabled(provider: String) {}
    }

    private fun startLocation() {
        locationManager = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        try {
            lastLoc = locationManager.getLastKnownLocation(LocationManager.GPS_PROVIDER)
                ?: locationManager.getLastKnownLocation(LocationManager.NETWORK_PROVIDER)
            locationManager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 2000L, 0f, locationListener)
        } catch (e: SecurityException) { /* permiso no otorgado aun */ }
    }

    private fun stopLocation() {
        try { locationManager.removeUpdates(locationListener) } catch (e: Exception) {}
    }

    // ---------------- golpeteo: protocolo "tap and listen" via microfono ----------------
    // Detector de picos de energia con piso de ruido adaptativo (NO reconocimiento de voz,
    // NO ML) + busqueda de ritmo regular. El microfono capta el golpe aunque el telefono no
    // este pegado a la estructura (a diferencia de usar el acelerometro, que si lo necesita).
    private var audioRecorder: AudioRecord? = null
    private var audioThread: Thread? = null
    private val recentTaps = mutableListOf<Long>()
    private val recentFreqs = mutableListOf<Int>()   // Hz dominante de cada pico, para clasificar
    private var lastPatternAt = 0L

    /**
     * Frecuencia dominante por zero-crossing rate: cuantas veces la onda cruza el cero
     * en la ventana. Equivale a la frecuencia fundamental para un sonido con un tono
     * dominante, y cuesta O(n) sumas -- una FFT daria lo mismo aca y gastaria mucha
     * mas bateria, que en campo importa. Umbral chico para ignorar ruido de fondo.
     */
    private fun dominantHz(frame: ShortArray, n: Int, sampleRate: Int): Int {
        var cruces = 0
        for (i in 1 until n) {
            if ((frame[i - 1] < 0 && frame[i] >= 0) || (frame[i - 1] >= 0 && frame[i] < 0)) cruces++
        }
        return (cruces * sampleRate) / (2 * max(1, n))
    }

    private fun startTapDetector() {
        val sampleRate = 16000
        val minBuf = AudioRecord.getMinBufferSize(sampleRate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (minBuf <= 0) return
        val recorder = try {
            AudioRecord(MediaRecorder.AudioSource.MIC, sampleRate, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, max(minBuf, sampleRate / 10))
        } catch (e: SecurityException) { return } catch (e: Exception) { return }
        if (recorder.state != AudioRecord.STATE_INITIALIZED) { recorder.release(); return }
        audioRecorder = recorder

        audioThread = Thread {
            try {
                recorder.startRecording()
                val frame = ShortArray(sampleRate / 50)   // ventanas de 20ms
                var noiseFloor = 60.0
                var lastOnsetAt = 0L
                var sobreUmbral = false   // deteccion por FLANCO (silencio->pico), no por nivel:
                // ruido sostenido (lluvia, generador, obra) se queda arriba del umbral todo el
                // tiempo -- sin flanco no genera un tren de "golpes" regulares falsos.
                while (alive) {
                    val n = recorder.read(frame, 0, frame.size)
                    if (n <= 0) continue
                    var sumSq = 0.0
                    for (i in 0 until n) sumSq += frame[i].toDouble() * frame[i].toDouble()
                    val energy = sqrt(sumSq / n)
                    val now = System.currentTimeMillis()
                    val arriba = energy > noiseFloor * 4.0
                    if (arriba && !sobreUmbral && now - lastOnsetAt > TAP_MIN_MS) {
                        lastOnsetAt = now
                        val hz = dominantHz(frame, n, sampleRate)
                        synchronized(recentTaps) {
                            recentTaps.add(now)
                            recentFreqs.add(hz)
                            while (recentTaps.isNotEmpty() && now - recentTaps[0] > TAP_WINDOW_MS) {
                                recentTaps.removeAt(0); recentFreqs.removeAt(0)   // en paralelo: mismo indice
                            }
                            evaluateTapPattern(now)
                        }
                    } else if (!arriba) {
                        // piso de ruido sigue lento al ambiente cuando NO hay pico
                        noiseFloor = max(30.0, noiseFloor * 0.98 + energy * 0.02)
                    }
                    sobreUmbral = arriba
                }
            } catch (e: Exception) {
            } finally {
                try { recorder.stop() } catch (e: Exception) {}
                recorder.release()
            }
        }.apply { start() }
    }

    private fun evaluateTapPattern(now: Long) {
        if (recentTaps.size < 3) return
        if (now - lastPatternAt < TAP_COOLDOWN_MS) return   // no spamear el mismo patron
        val intervals = recentTaps.zipWithNext { a, b -> b - a }
        if (intervals.any { it < TAP_MIN_MS || it > TAP_MAX_MS }) return   // no es ritmo deliberado
        val avg = intervals.average()
        if (intervals.maxOf { abs(it - avg) } > avg * 0.5) return          // muy irregular
        lastPatternAt = now
        tapDetectedAt = now
        // frecuencia mediana de los picos: dato CRUDO para que el board lo interprete.
        // La app NO decide "esto es una voz" -- solo reporta el Hz medido, y quien mira
        // el board hace el triage con el contexto que la app no tiene.
        val hzMediana = recentFreqs.sorted().let { it[it.size / 2] }
        tapHz = hzMediana
        val cada = if (avg < 1000) "${(avg / 100).toInt() * 100} ms" else "%.1f s".format(avg / 1000)
        tapPattern = "${recentTaps.size} golpes cada ~$cada · $hzMediana Hz"
    }

    private fun stopTapDetector() {
        audioThread?.interrupt()
        try { audioRecorder?.stop() } catch (e: Exception) {}
        audioRecorder?.release()
        synchronized(recentTaps) { recentTaps.clear() }
    }

    // ---------------- reporte cada REPORT_MS ----------------
    private fun startReportLoop() {
        reportThread = Thread {
            while (alive) {
                try { reportOnce() } catch (e: Exception) { lastStatus = "Error: ${e.message}" }
                updateNotification()
                try { Thread.sleep(REPORT_MS) } catch (e: InterruptedException) { return@Thread }
            }
        }.apply { start() }
    }

    private fun reportOnce() {
        val loc = lastLoc
        val dets = JSONArray()
        for ((mac, info) in bleSeen) {
            dets.put(JSONObject().put("mac", mac).put("rssi", info.first)
                .put("cls", "WEARABLE").put("label", info.second))
        }
        for ((ssid, rssi) in wifiSos) {
            // sin MAC real de AP disponible sin mas permisos: usamos el SSID como id logico
            dets.put(JSONObject().put("mac", "AP-$ssid").put("rssi", rssi)
                .put("cls", "SOS").put("label", ssid))
        }
        // golpeteo reciente (ultimos 25s): se manda una vez, no en cada ciclo de 3s,
        // para no llenar el board de entradas repetidas del mismo patron
        if (tapPattern != null && System.currentTimeMillis() - tapDetectedAt < 25000) {
            dets.put(JSONObject().put("mac", "TAP-$tapDetectedAt").put("rssi", 0)
                .put("cls", "GOLPETEO").put("label", tapPattern).put("hz", tapHz))
        }
        val body = JSONObject().apply {
            put("node", nodeId)
            put("lat", loc?.latitude)
            put("lon", loc?.longitude)
            put("acc", loc?.accuracy)
            put("detections", dets)
            // capacidad real de esta app: nunca probe requests (Android no lo expone, con o sin root)
            put("caps", JSONArray(listOf("ble", "wifi-ap", "gps")))
        }
        // sin red, post() lanza excepcion: se trata igual que un fallo -> al buffer
        val code = try { post("$server/api/report", body) } catch (e: Exception) { 0 }
        if (code == 200) enviarPendientes() else guardarPendiente(body)
        detections = bleSeen.map { (mac, info) -> Detection(mac, "WEARABLE", info.first, distOf(info.first), info.second) } +
            wifiSos.map { (ssid, rssi) -> Detection("AP-$ssid", "SOS", rssi, distOf(rssi), ssid) }
        bleCount = bleSeen.size
        sosCount = wifiSos.size
        gpsAcc = loc?.accuracy
        lastHttpCode = code
        lastSentAt = System.currentTimeMillis()
        val ubic = if (loc == null) "buscando ubicación" else "ubicación ±${loc.accuracy.toInt()}m"
        val envio = if (code == 200) "enviado al equipo"
                    else "sin señal · ${pendientes.size} guardados"
        lastStatus = "${dets.length()} señales · $ubic · $envio"
    }

    // ---------------- buffer sin señal ----------------
    // En un derrumbe la red celular se cae o se satura. Sin esto, cada deteccion que
    // no se pudo enviar se PERDIA para siempre -- justo las de la zona peor comunicada,
    // que suele ser la mas critica. Se guardan y se reenvian cuando vuelve la señal.
    private val pendientes = java.util.concurrent.ConcurrentLinkedQueue<String>()
    private val PENDIENTES_MAX = 500      // ~25 min de reportes; despues se tira lo mas viejo

    private fun guardarPendiente(body: JSONObject) {
        pendientes.add(body.toString())
        while (pendientes.size > PENDIENTES_MAX) pendientes.poll()
    }

    private fun enviarPendientes() {
        var n = 0
        while (alive && n < 20) {          // de a 20 por ciclo: no saturar al reconectar
            val s = pendientes.peek() ?: return
            try {
                if (post("$server/api/report", JSONObject(s)) != 200) return
                pendientes.poll()
                n++
            } catch (e: Exception) { return }
        }
    }

    private fun post(urlStr: String, body: JSONObject): Int {
        val conn = URL(urlStr).openConnection() as HttpURLConnection
        conn.requestMethod = "POST"
        conn.setRequestProperty("Content-Type", "application/json")
        conn.setRequestProperty("X-Key", key)
        conn.doOutput = true
        conn.connectTimeout = 8000
        conn.readTimeout = 8000
        conn.outputStream.use { it.write(body.toString().toByteArray()) }
        val code = conn.responseCode
        conn.disconnect()
        return code
    }

    // ---------------- notificacion foreground (obligatoria, visible siempre) ----------------
    private fun buildNotification(text: String): Notification {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL_ID, "HOPE SOS Colombia", NotificationManager.IMPORTANCE_LOW)
            (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).createNotificationChannel(channel)
        }
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("HOPE SOS Colombia — buscando")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.ic_menu_compass)
            .setOngoing(true)
            .build()
    }

    private fun updateNotification() {
        val mgr = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        mgr.notify(NOTIF_ID, buildNotification(lastStatus))
    }
}
