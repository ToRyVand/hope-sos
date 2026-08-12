package com.hopesoscolombia.app

import android.annotation.SuppressLint
import android.os.Bundle
import android.webkit.GeolocationPermissions
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.appcompat.app.AppCompatActivity

/**
 * El mapa del equipo (dashboard.html del board) dentro de la app, via WebView.
 *
 * ponytail: NO se reimplementa el mapa en nativo. El board web ya existe, ya es
 * responsive (arreglado para mobile), y mantener dos interfaces que muestran lo
 * mismo seria duplicar trabajo y divergir. Un WebView apuntando al board da la
 * misma funcionalidad completa (mapa, radar, triangulacion, chat, perimetro) sin
 * mantener nada nuevo.
 */
class MapActivity : AppCompatActivity() {

    private lateinit var web: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_map)
        web = findViewById(R.id.web)
        title = "Mapa del equipo"
        findViewById<android.widget.Button>(R.id.backToRadarBtn).setOnClickListener { finish() }

        web.settings.javaScriptEnabled = true          // el board es todo JS (Leaflet + canvas)
        web.settings.domStorageEnabled = true          // localStorage: guarda nombre/nota del nodo
        web.settings.databaseEnabled = true
        // el board usa prompt()/confirm() para nombrar el nodo y resolver marcas:
        // sin un WebChromeClient que los soporte, esos dialogos no aparecen y las
        // funciones quedan muertas dentro de la app aunque anden en el navegador.
        web.settings.javaScriptCanOpenWindowsAutomatically = true
        web.settings.setSupportZoom(true)
        web.settings.builtInZoomControls = true
        web.settings.displayZoomControls = false       // pinch si, botones feos no
        web.settings.useWideViewPort = true
        web.settings.loadWithOverviewMode = true
        // cache: si se cae la red en el sitio, al menos carga lo ultimo que vio
        web.settings.cacheMode = android.webkit.WebSettings.LOAD_DEFAULT
        web.webViewClient = object : WebViewClient() {
            override fun onReceivedError(v: WebView?, req: android.webkit.WebResourceRequest?,
                                         err: android.webkit.WebResourceError?) {
                // sin internet el WebView muestra una pagina de error de Chrome que no
                // dice nada util en campo -- mejor un mensaje claro y un boton de volver
                if (req?.isForMainFrame == true) {
                    v?.loadData(ERROR_HTML, "text/html; charset=utf-8", null)
                }
            }
        }
        // el board pide GPS para el modo testigo. El permiso de Android ya lo pidio
        // MainActivity antes de llegar aca; esto solo concede el permiso a nivel WebView.
        web.webChromeClient = object : WebChromeClient() {
            override fun onGeolocationPermissionsShowPrompt(origin: String?, callback: GeolocationPermissions.Callback?) {
                callback?.invoke(origin, true, false)
            }
        }
        // El mapa es PUBLICO: se abre sin clave. En emergencia un voluntario tiene que
        // poder ver donde ayudar sin pedirle permiso a nadie. Si el usuario es
        // coordinador y guardo su clave, se usa esa (le habilita borrar el perimetro,
        // resolver marcas de otros y exportar el historial).
        val coord = getSharedPreferences("hope", MODE_PRIVATE).getString("coordKey", null)
        val url = if (coord.isNullOrBlank()) MainActivity.SERVER + "/"
                  else "${MainActivity.SERVER}/?key=$coord"
        web.loadUrl(url)
    }

    // el boton atras del celular navega dentro del board antes de cerrar la pantalla
    @Suppress("DEPRECATION")
    override fun onBackPressed() {
        if (web.canGoBack()) web.goBack() else super.onBackPressed()
    }

    // Opcion para coordinadores: entrar con su clave habilita borrar el perimetro,
    // resolver marcas de otros y exportar. Va en el menu y no en pantalla para no
    // estorbarle al voluntario, que es el caso comun.
    override fun onCreateOptionsMenu(menu: android.view.Menu?): Boolean {
        menu?.add(0, 1, 0, "Entrar como coordinador")
        menu?.add(0, 2, 1, "Salir del modo coordinador")
        return true
    }

    override fun onOptionsItemSelected(item: android.view.MenuItem): Boolean {
        val prefs = getSharedPreferences("hope", MODE_PRIVATE)
        when (item.itemId) {
            1 -> {
                val input = android.widget.EditText(this).apply { hint = "clave del coordinador" }
                androidx.appcompat.app.AlertDialog.Builder(this)
                    .setTitle("Entrar como coordinador")
                    .setMessage("Solo si le dieron una clave. Sin ella igual puede ver el mapa, escribir en el chat y poner marcas.")
                    .setView(input)
                    .setPositiveButton("Entrar") { _, _ ->
                        val k = input.text.toString().trim()
                        if (k.isNotBlank()) {
                            prefs.edit().putString("coordKey", k).apply()
                            web.loadUrl("${MainActivity.SERVER}/?key=$k")
                        }
                    }
                    .setNegativeButton("Cancelar", null)
                    .show()
            }
            2 -> {
                prefs.edit().remove("coordKey").apply()
                web.loadUrl(MainActivity.SERVER + "/")
            }
        }
        return true
    }

    companion object {
        private val ERROR_HTML = """
            <html><body style="background:#0E2129;color:#F2F1EE;font-family:sans-serif;
              text-align:center;padding:3rem 1.5rem">
              <h2 style="color:#2FE0DA">Sin conexión</h2>
              <p>No se pudo cargar el mapa del equipo. Revise si tiene internet.</p>
              <p style="color:#8FA9B4;font-size:.9rem">El radar de su celular sigue
              funcionando sin internet: vuelva atrás para verlo.</p>
            </body></html>""".trimIndent()
    }

    override fun onDestroy() {
        web.destroy()
        super.onDestroy()
    }
}
