package com.hopesoscolombia.app

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat

/**
 * 1 Activity, 1 boton: prende/apaga el paquete completo de monitoreo
 * (BLE + WiFi APs + GPS -> POST /api/report en ScanService, foreground,
 * corre con la pantalla apagada). Server/KEY del board de produccion,
 * mismo criterio que el KEY hardcodeado en dashboard.html.
 *
 * La tarjeta de estado (3 filas) existe para que quien la usa ENTIENDA que
 * hace la app en cada momento -- pedido explicito: mas diseno, no mas botones.
 */
class MainActivity : AppCompatActivity() {
    companion object {
        const val SERVER = "https://TU-SERVIDOR.example"
        // Clave de SOLO ENVIO. Va dentro del APK publico y se puede extraer del
        // binario en 30 segundos (verificado en auditoria) -- por eso NO permite leer
        // el mapa ni administrar nada. Si se filtra, el peor caso es ruido en el
        // radar, no fuga de datos ni sabotaje. La clave de coordinador nunca viaja
        // en la app: el mapa se abre con el link que da el coordinador.
        const val KEY = "TU-CLAVE-DE-ENVIO"
    }

    private lateinit var toggleBtn: Button
    private lateinit var bleStatus: TextView
    private lateinit var wifiStatus: TextView
    private lateinit var gpsStatus: TextView
    private lateinit var tapStatus: TextView
    private lateinit var tapBanner: LinearLayout
    private lateinit var tapBannerDetail: TextView
    private lateinit var lastSentText: TextView
    private lateinit var radarView: RadarView
    private val ui = Handler(Looper.getMainLooper())

    private val requestPerms = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { granted ->
        if (granted.values.all { it }) startScanning()
        else lastSentText.text = "Faltan permisos. La app necesita ubicación, bluetooth y micrófono para poder buscar."
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        toggleBtn = findViewById(R.id.toggleBtn)
        bleStatus = findViewById(R.id.bleStatus)
        wifiStatus = findViewById(R.id.wifiStatus)
        gpsStatus = findViewById(R.id.gpsStatus)
        tapStatus = findViewById(R.id.tapStatus)
        tapBanner = findViewById(R.id.tapBanner)
        tapBannerDetail = findViewById(R.id.tapBannerDetail)
        lastSentText = findViewById(R.id.lastSentText)
        radarView = findViewById(R.id.radarView)
        toggleBtn.setOnClickListener {
            if (ScanService.running) stopScanning() else requestPerms.launch(neededPermissions())
        }
        findViewById<Button>(R.id.mapBtn).setOnClickListener {
            startActivity(Intent(this, MapActivity::class.java))
        }
        pollStatus()
    }

    private fun neededPermissions(): Array<String> {
        val perms = mutableListOf(android.Manifest.permission.ACCESS_FINE_LOCATION, android.Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            perms += android.Manifest.permission.BLUETOOTH_SCAN
            perms += android.Manifest.permission.BLUETOOTH_CONNECT
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            perms += android.Manifest.permission.POST_NOTIFICATIONS
        }
        return perms.toTypedArray()
    }

    private fun startScanning() {
        val intent = Intent(this, ScanService::class.java)
            .putExtra(ScanService.EXTRA_SERVER, SERVER)
            .putExtra(ScanService.EXTRA_KEY, KEY)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) startForegroundService(intent) else startService(intent)
        toggleBtn.text = "⏸ Parar la búsqueda"
    }

    private fun stopScanning() {
        stopService(Intent(this, ScanService::class.java))
        toggleBtn.text = "▶ Empezar a buscar"
        setIdleStatus()
    }

    private fun setIdleStatus() {
        val gris = ContextCompat.getColor(this, R.color.muted)
        bleStatus.text = "apagado"; bleStatus.setTextColor(gris)
        wifiStatus.text = "apagado"; wifiStatus.setTextColor(gris)
        gpsStatus.text = "apagado"; gpsStatus.setTextColor(gris)
        tapStatus.text = "apagado"; tapStatus.setTextColor(gris)
        tapBanner.visibility = android.view.View.GONE
        lastSentText.text = "Apagado. Toque el botón para empezar a buscar."
    }

    private fun pollStatus() {
        val running = ScanService.running
        toggleBtn.text = if (running) "⏸ Parar la búsqueda" else "▶ Empezar a buscar"
        if (!running) {
            setIdleStatus()
            radarView.update(emptyList())
        } else {
            radarView.update(ScanService.detections)
            val ok = ContextCompat.getColor(this, R.color.ok)
            val gris = ContextCompat.getColor(this, R.color.muted)
            val nBle = ScanService.bleCount
            bleStatus.text = if (nBle == 0) "buscando…" else "$nBle encontrado" + if (nBle > 1) "s" else ""
            bleStatus.setTextColor(if (nBle == 0) gris else ok)
            val nSos = ScanService.sosCount
            wifiStatus.text = if (nSos == 0) "buscando…" else "$nSos encontrada" + if (nSos > 1) "s" else ""
            wifiStatus.setTextColor(if (nSos == 0) gris else ok)
            val acc = ScanService.gpsAcc
            if (acc != null) { gpsStatus.text = "listo (±${acc.toInt()} m)"; gpsStatus.setTextColor(ok) }
            else { gpsStatus.text = "buscando…"; gpsStatus.setTextColor(gris) }
            val tapAgeS = if (ScanService.tapDetectedAt == 0L) -1 else (System.currentTimeMillis() - ScanService.tapDetectedAt) / 1000
            if (tapAgeS in 0..25) {
                tapStatus.text = "¡se oyó algo!"; tapStatus.setTextColor(ok)
                tapBanner.visibility = android.view.View.VISIBLE
                tapBannerDetail.text = "${ScanService.tapPattern} · hace ${tapAgeS} segundos"
            } else {
                tapStatus.text = "escuchando…"; tapStatus.setTextColor(gris)
                tapBanner.visibility = android.view.View.GONE
            }
            val secs = if (ScanService.lastSentAt == 0L) -1 else (System.currentTimeMillis() - ScanService.lastSentAt) / 1000
            lastSentText.text = when {
                secs < 0 -> "Conectando con el mapa del equipo…"
                ScanService.lastHttpCode == 200 -> "✅ Mandando todo al mapa del equipo (hace ${secs} seg)"
                else -> "⚠️ Sin señal. Sigue buscando y guardando: se envía solo cuando vuelva el internet."
            }
        }
        ui.postDelayed({ pollStatus() }, 1500)
    }

    override fun onDestroy() {
        ui.removeCallbacksAndMessages(null)
        super.onDestroy()
    }
}
