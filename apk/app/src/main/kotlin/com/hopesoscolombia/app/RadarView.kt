package com.hopesoscolombia.app

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.SweepGradient
import android.util.AttributeSet
import android.view.View
import android.view.animation.LinearInterpolator
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin

/** Detectado ahora: lo produce ScanService, lo consume RadarView (y el POST a /api/report). */
data class Detection(val mac: String, val cls: String, val rssi: Int, val distM: Double, val label: String)

/**
 * Radar local: lo que ESTE telefono esta detectando ahora mismo, sin depender
 * de internet ni del board web. Distancia = RSSI (mismo modelo que dashboard.html,
 * TX=-45 N=3.0). Angulo = hash estable del MAC, NO es direccion real -- un telefono
 * sin antena direccional no puede saber de donde viene la senal. Por eso el aviso
 * fijo abajo del dibujo: mostrar un angulo falso como si fuera real seria mentir
 * con la misma precision que el resto del proyecto evita prometer.
 *
 * Estetica clasica de radar verde (pedido del usuario). Los puntos SIGUEN coloreados
 * por clase (rojo=SOS, ambar=WEARABLE) a proposito: ese color es triage, no decoracion
 * -- pintar todo verde le sacaria el significado.
 */
class RadarView @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null
) : View(context, attrs) {

    private var dets: List<Detection> = emptyList()
    private val bg = Paint().apply { color = Color.parseColor("#031A0B") }
    private val ring = Paint().apply { color = Color.parseColor("#1F6B3A"); style = Paint.Style.STROKE; strokeWidth = 2f }
    private val center = Paint().apply { color = Color.parseColor("#4CFF8A"); isAntiAlias = true }
    private val dot = Paint().apply { isAntiAlias = true }
    private val dotHalo = Paint().apply { color = Color.parseColor("#031A0B"); isAntiAlias = true }
    private val label = Paint().apply { color = Color.parseColor("#6FCE8F"); textSize = 28f; isAntiAlias = true; textAlign = Paint.Align.CENTER }
    private val sweepPaint = Paint().apply { isAntiAlias = true; style = Paint.Style.FILL }
    private var sweepAngle = 0f
    private var animator: ValueAnimator? = null

    fun update(newDets: List<Detection>) {
        dets = newDets
        invalidate()
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        // barrido continuo tipo sonar -- puramente decorativo, no representa un escaneo
        // fisico real (el escaneo BLE/WiFi de verdad es omnidireccional, no rotativo)
        animator = ValueAnimator.ofFloat(0f, 360f).apply {
            duration = 2600
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener { sweepAngle = it.animatedValue as Float; invalidate() }
            start()
        }
    }

    override fun onDetachedFromWindow() {
        animator?.cancel(); animator = null
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat(); val h = height.toFloat()
        val cx = w / 2; val cy = h / 2
        val maxR = (minOf(w, h) / 2) * 0.85f
        canvas.drawRect(0f, 0f, w, h, bg)

        // barrido: gradiente verde que se desvanece detras del "haz", rotado con la animacion
        sweepPaint.shader = SweepGradient(
            cx, cy,
            intArrayOf(Color.parseColor("#664CFF8A"), Color.TRANSPARENT, Color.TRANSPARENT),
            floatArrayOf(0f, 0.28f, 1f)
        ).apply { setLocalMatrix(Matrix().apply { setRotate(sweepAngle, cx, cy) }) }
        canvas.drawCircle(cx, cy, maxR, sweepPaint)

        val maxDist = max(60.0, dets.maxOfOrNull { it.distM } ?: 60.0)
        for (frac in listOf(0.33f, 0.66f, 1f)) {
            canvas.drawCircle(cx, cy, maxR * frac, ring)
            val m = (maxDist * frac).toInt()
            canvas.drawText("${m}m", cx, cy - maxR * frac - 8f, label)
        }
        canvas.drawCircle(cx, cy, 9f, center)

        for (d in dets) {
            val r = (maxR * (d.distM / maxDist).coerceIn(0.06, 1.0)).toFloat()
            // angulo estable por MAC: agrupa visualmente, pero NO es una direccion real
            val ang = Math.toRadians(((d.mac.hashCode() and 0x7fffffff) % 360).toDouble())
            val px = cx + r * cos(ang).toFloat()
            val py = cy + r * sin(ang).toFloat()
            dot.color = colorFor(d.cls)
            canvas.drawCircle(px, py, 10f, dotHalo)
            canvas.drawCircle(px, py, 8f, dot)
        }

        if (dets.isEmpty()) {
            // centrado, no debajo de los anillos -- ahi puede quedar fuera de los limites
            // de la vista (Canvas.drawText no hace clip-aware wrapping, se recorta solo)
            canvas.drawText("Sin señales detectadas todavía", cx, cy + 6f, label)
        }
    }

    private fun colorFor(cls: String) = when (cls) {
        "SOS" -> Color.parseColor("#FF3B2F")
        "WEARABLE" -> Color.parseColor("#FFB300")
        else -> Color.parseColor("#8B8B93")
    }
}
