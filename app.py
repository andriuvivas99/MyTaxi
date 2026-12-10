from datetime import datetime
import json
import os
import re
import xml.etree.ElementTree as ET

import pandas as pd
import pydeck as pdk
import pytz
import requests
import streamlit as st
from streamlit_autorefresh import st_autorefresh

# Gemini es opcional: el panel básico funciona sin clave y sin IA.
try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

# ------------------------------------------------------------
# 1. CONFIGURACIÓN
# ------------------------------------------------------------
st.set_page_config(
    page_title="Radar Taxi Madrid",
    page_icon="🚕",
    layout="wide",
    initial_sidebar_state="collapsed",
)
st_autorefresh(interval=300_000, key="radar_taxi_madrid_5min")

st.markdown(
    """
    <style>
    .stApp { background-color: #0d1117; color: #f0f6fc; }
    .panel-card {
        background: #161b22; border: 1px solid #30363d;
        border-radius: 12px; padding: 16px; margin-bottom: 14px;
        font-size: 15px; line-height: 1.5;
    }
    .avoid-card {
        background: #261417; border: 1px solid #6e272e;
        border-left: 6px solid #f85149; border-radius: 12px;
        padding: 16px; margin-bottom: 14px; line-height: 1.5;
    }
    .enter-card {
        background: #102419; border: 1px solid #1f5c38;
        border-left: 6px solid #3fb950; border-radius: 12px;
        padding: 16px; margin-bottom: 14px; line-height: 1.5;
    }
    .badge-info {
        background: #1f2937; border: 1px solid #374151;
        border-radius: 10px; padding: 12px 16px; margin-bottom: 16px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

NODOS_BASE = [
    {"nodo": "Chamartín", "lat": 40.4721, "lon": -3.6826, "base": 65,
     "motivo": "Estación AVE/Cercanías y acceso norte"},
    {"nodo": "Atocha", "lat": 40.4065, "lon": -3.6896, "base": 62,
     "motivo": "Nodo ferroviario y enlace centro/sur"},
    {"nodo": "Barajas T4", "lat": 40.4918, "lon": -3.5934, "base": 70,
     "motivo": "Llegadas aéreas y terminales"},
    {"nodo": "Movistar Arena", "lat": 40.4239, "lon": -3.6718, "base": 50,
     "motivo": "Conciertos/deporte y entorno Goya"},
    {"nodo": "Gran Vía", "lat": 40.4203, "lon": -3.7058, "base": 58,
     "motivo": "Teatros, cines y ocio centro"},
    {"nodo": "Bernabéu", "lat": 40.4531, "lon": -3.6883, "base": 52,
     "motivo": "Eventos deportivos y eje Castellana"},
    {"nodo": "Metropolitano", "lat": 40.4362, "lon": -3.5995, "base": 48,
     "motivo": "Eventos este y acceso M-40"},
]

URL_CLIMA = (
    "https://api.open-meteo.com/v1/forecast?"
    "latitude=40.4168&longitude=-3.7038&current=temperature_2m,precipitation,rain"
    "&timezone=Europe%2FMadrid"
)
URL_INCIDENCIAS = "https://informo.madrid.es/informo/tmadrid/incid_aytomadrid.xml"
URL_TRAFICO = "https://informo.madrid.es/informo/tmadrid/pm.xml"


def texto_xml(elemento, etiqueta, defecto=""):
    nodo = elemento.find(etiqueta)
    return (nodo.text or "").strip() if nodo is not None else defecto


@st.cache_data(ttl=240, show_spinner=False)
def obtener_sensores_madrid():
    clima = "No disponible"
    lluvia_mm = 0.0
    incidencias = []
    retenciones = []
    avisos_error = []

    try:
        r = requests.get(URL_CLIMA, timeout=8)
        r.raise_for_status()
        actual = r.json().get("current", {})
        temp = actual.get("temperature_2m")
        lluvia_mm = float(actual.get("rain", actual.get("precipitation", 0)) or 0)
        clima = f"{temp if temp is not None else '?'} °C | Lluvia: {lluvia_mm:.1f} mm"
    except (requests.RequestException, ValueError, TypeError) as exc:
        avisos_error.append(f"Clima: {type(exc).__name__}")

    try:
        r = requests.get(URL_INCIDENCIAS, timeout=10)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for inc in root.findall(".//Incidencia")[:40]:
            tipo = texto_xml(inc, "tipo", "Incidencia")
            calle = texto_xml(inc, "nom_calle")
            desc = texto_xml(inc, "descripcion")
            if calle or desc:
                incidencias.append(f"• [{tipo}] {calle}: {desc}".strip())
    except (requests.RequestException, ET.ParseError, ValueError) as exc:
        avisos_error.append(f"Incidencias: {type(exc).__name__}")

    try:
        r = requests.get(URL_TRAFICO, timeout=12)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for pm in root.findall(".//pm"):
            nivel = texto_xml(pm, "nivelServicio")
            desc = texto_xml(pm, "descripcion")
            if nivel in ("3", "4") and desc:
                estado = "COLAPSO" if nivel == "4" else "RETENCIÓN"
                retenciones.append(f"• [{estado}] {desc}")
    except (requests.RequestException, ET.ParseError, ValueError) as exc:
        avisos_error.append(f"Tráfico: {type(exc).__name__}")

    return {
        "clima": clima,
        "lluvia_mm": lluvia_mm,
        "incidencias": incidencias,
        "retenciones": retenciones,
        "errores": avisos_error,
    }


def puntuaciones_locales(sensores, hora):
    """Estimación heurística orientativa; no son peticiones reales de taxi."""
    lluvia = sensores["lluvia_mm"]
    retenciones = len(sensores["retenciones"])
    incidencias = len(sensores["incidencias"])
    h = hora.hour
    laboral_punta = (7 <= h <= 10) or (17 <= h <= 20)
    noche_ocio = 21 <= h <= 23
    factores = {
        "Chamartín": 8 if laboral_punta else 0,
        "Atocha": 10 if laboral_punta else 3,
        "Barajas T4": 8,
        "Movistar Arena": 8 if noche_ocio else 0,
        "Gran Vía": 10 if noche_ocio else (5 if 13 <= h <= 16 else 0),
        "Bernabéu": 5 if 17 <= h <= 22 else 0,
        "Metropolitano": 4 if 17 <= h <= 22 else 0,
    }
    penalizacion = min(12, retenciones * 2 + incidencias // 4)
    lluvia_bonus = min(8, round(lluvia * 2))
    resultado = {}
    for nodo in NODOS_BASE:
        valor = nodo["base"] + factores[nodo["nodo"]] + lluvia_bonus - penalizacion
        resultado[nodo["nodo"]] = max(20, min(95, int(valor)))
    return resultado
    def obtener_cliente_gemini():
    clave = ""
    try:
        clave = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        pass
    clave = clave or os.getenv("GEMINI_API_KEY", "")
    if not clave or genai is None:
        return None
    try:
        return genai.Client(api_key=clave)
    except Exception:
        return None


def construir_prompt(zona, sensores, fecha, hora):
    incidencias = "\n".join(sensores["incidencias"][:30]) or "No hay incidencias disponibles."
    trafico = "\n".join(sensores["retenciones"][:30]) or "No hay retenciones graves disponibles."
    return f"""
Eres un asistente operativo para un taxista de Madrid. Fecha: {fecha}. Hora local: {hora}.
Zona prioritaria: {zona}. Clima: {sensores['clima']}.
Incidencias municipales:
{incidencias}
Retenciones de tráfico:
{trafico}

Consulta información pública actual de HOY en Madrid mediante Google Search si está disponible:
eventos y hora probable de finalización/salida en Movistar Arena, Gran Vía,
Bernabéu, Metropolitano y otros recintos; estado público de Aena-Barajas,
Adif/Cercanías y EMT. No inventes datos ni afirmes que has consultado un
servicio si no puedes verificarlo. Distingue hora publicada de hora estimada.
No tienes acceso a demanda privada de VTC, emisoras ni solicitudes reales de taxi.

Devuelve exactamente cinco bloques separados por |||:
1. Eventos, hora de inicio y salida estimada; Aena, Adif, EMT y clima.
2. Presión de demanda potencial y por qué; indica incertidumbres.
3. Vías o accesos a evitar según datos disponibles.
4. Posicionamiento y accesos alternativos; evita inventar rutas en tiempo real.
5. SOLO un JSON válido con puntuaciones 20-95 para estos nombres exactos:
"Chamartín", "Atocha", "Barajas T4", "Movistar Arena", "Gran Vía",
"Bernabéu", "Metropolitano".
Las puntuaciones son estimaciones, no demanda observada. Si no hay datos
fiables para un recinto, usa valores prudentes.
""".strip()


@st.cache_data(ttl=600, show_spinner=False)
def generar_panel_ia(zona, clima, lluvia_mm, incidencias, retenciones, fecha, franja_hora):
    cliente = obtener_cliente_gemini()
    if cliente is None:
        return None, "Gemini no configurado: se muestra el panel de sensores y estimación local."

    prompt = construir_prompt(
        zona,
        {
            "clima": clima,
            "lluvia_mm": lluvia_mm,
            "incidencias": incidencias,
            "retenciones": retenciones,
        },
        fecha,
        franja_hora,
    )

    try:
        respuesta = cliente.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[{"google_search": {}}],
                temperature=0.2,
            ),
        )
        texto = (respuesta.text or "").strip()
        if not texto:
            return None, "Gemini respondió sin contenido. Se usa el modo local."
        return texto, None

    except Exception as exc:
        # No se presupone que cualquier excepción sea un error 429.
        return None, (
            f"Gemini no disponible ({type(exc).__name__}). "
            "Se usa el modo local."
        )


def extraer_json(texto):
    if not texto:
        return {}

    limpio = texto.strip()
    limpio = re.sub(
        r"```(?:json)?",
        "",
        limpio,
        flags=re.IGNORECASE,
    ).replace("```", "")

    inicio = limpio.find("{")
    fin = limpio.rfind("}")

    if inicio < 0 or fin <= inicio:
        return {}

    try:
        dato = json.loads(limpio[inicio:fin + 1])
        return dato if isinstance(dato, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def separar_bloques(texto):
    partes = [p.strip() for p in (texto or "").split("|||")]
    partes += [""] * (5 - len(partes))
    return partes[:5]


def construir_dataframe_mapa(puntuaciones):
    filas = []

    for item in NODOS_BASE:
        valor = puntuaciones.get(item["nodo"], item["base"])

        try:
            valor = max(20, min(95, int(float(valor))))
        except (ValueError, TypeError):
            valor = item["base"]

        filas.append({
            "nodo": item["nodo"],
            "lat": item["lat"],
            "lon": item["lon"],
            "puntuacion": valor,
            "radio": valor * 14,
            "motivo": item["motivo"],
        })

    return pd.DataFrame(filas)
    # ------------------------------------------------------------
# 2. INTERFAZ
# ------------------------------------------------------------
tz = pytz.timezone("Europe/Madrid")
ahora = datetime.now(tz)
fecha_hoy = ahora.strftime("%d/%m/%Y")
hora_actual = ahora.strftime("%H:%M")

col_izq, col_der = st.columns([3, 1])

with col_izq:
    st.title("🚕 Radar Taxi Madrid")
    st.caption(
        f"Última carga: {hora_actual} ({fecha_hoy}) · "
        "Actualización cada 5 minutos"
    )

with col_der:
    if st.button("🔄 Actualizar ahora", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

zona = st.radio(
    "Zona de enfoque:",
    [
        "Todo Madrid",
        "Chamartín / Norte",
        "Atocha / Centro",
        "Barajas T1-T4 / IFEMA",
        "Salamanca / Movistar Arena",
        "Estadios / Ocio",
    ],
    horizontal=True,
)

with st.spinner("Leyendo sensores públicos de Madrid y meteorología..."):
    sensores = obtener_sensores_madrid()

st.markdown(
    f'<div class="badge-info">🌤️ <strong>Clima:</strong> '
    f'{sensores["clima"]}</div>',
    unsafe_allow_html=True,
)

if sensores["errores"]:
    st.caption(
        "Avisos de sensores: " + " · ".join(sensores["errores"])
    )

cliente_disponible = obtener_cliente_gemini()

if cliente_disponible:
    # Se redondea la hora para que la caché pueda reutilizarse.
    franja_cache = ahora.strftime("%Y-%m-%d %H:%M")
    franja_cache = franja_cache[:-1] + "0"

    with st.spinner("Consultando análisis de eventos y transporte con Gemini..."):
        raw, aviso_ia = generar_panel_ia(
            zona,
            sensores["clima"],
            sensores["lluvia_mm"],
            sensores["incidencias"],
            sensores["retenciones"],
            fecha_hoy,
            franja_cache,
        )
else:
    raw = None
    aviso_ia = (
        "Modo gratuito/local: añade GEMINI_API_KEY en Secrets "
        "para activar el análisis web con IA."
    )

puntuaciones = puntuaciones_locales(sensores, ahora)

if raw:
    bloques = separar_bloques(raw)
    puntuaciones_ia = extraer_json(bloques[4])

    if puntuaciones_ia:
        nombres_validos = {n["nodo"] for n in NODOS_BASE}
        puntuaciones.update({
            k: v
            for k, v in puntuaciones_ia.items()
            if k in nombres_validos
        })

    modo = "Análisis IA + sensores públicos"

else:
    bloques = [
        (
            "No hay análisis de eventos en tiempo real. "
            "Consulta las agendas oficiales de los recintos y "
            "los paneles de transporte."
        ),
        (
            "Estimación local basada en hora, lluvia e incidencias "
            "públicas. No representa demanda real de taxis."
        ),
        (
            "Consulta las incidencias municipales y el mapa de tráfico "
            "antes de dirigirte a una zona."
        ),
        (
            "Prioriza puntos legales de espera y comprueba el tráfico "
            "en una aplicación de navegación antes de circular."
        ),
        "",
    ]

    modo = "Sensores públicos + estimación local"

st.caption(f"Modo activo: **{modo}**")

if aviso_ia:
    st.info(aviso_ia)
    c1, c2 = st.columns(2)

with c1:
    st.markdown("### 🕒 Eventos y transporte")
    st.markdown(
        f'<div class="panel-card">'
        f'{bloques[0].replace(chr(10), "<br>")}'
        f'</div>',
        unsafe_allow_html=True,
    )

with c2:
    st.markdown("### 📊 Presión de demanda potencial")
    st.markdown(
        f'<div class="panel-card">'
        f'{bloques[1].replace(chr(10), "<br>")}'
        f'</div>',
        unsafe_allow_html=True,
    )

c3, c4 = st.columns(2)

with c3:
    st.markdown("### ⛔ Evitar pasar por")
    st.markdown(
        f'<div class="avoid-card">'
        f'{bloques[2].replace(chr(10), "<br>")}'
        f'</div>',
        unsafe_allow_html=True,
    )

with c4:
    st.markdown("### ✅ Posicionamiento")
    st.markdown(
        f'<div class="enter-card">'
        f'{bloques[3].replace(chr(10), "<br>")}'
        f'</div>',
        unsafe_allow_html=True,
    )

st.markdown("### 🗺️ Mapa de nodos")

st.caption(
    "Puntuación orientativa (20-95). No mide solicitudes reales "
    "ni garantiza encontrar servicios."
)

df_mapa = construir_dataframe_mapa(puntuaciones)

capa_nodos = pdk.Layer(
    "ScatterplotLayer",
    data=df_mapa,
    get_position="[lon, lat]",
    get_radius="radio",
    get_fill_color="[250, 176, 5, 165]",
    get_line_color="[255, 255, 255, 220]",
    line_width_min_pixels=1,
    pickable=True,
)

vista = pdk.ViewState(
    latitude=40.435,
    longitude=-3.675,
    zoom=11.2,
    pitch=0,
)

st.pydeck_chart(
    pdk.Deck(
        layers=[capa_nodos],
        initial_view_state=vista,
        tooltip={
            "text": "{nodo}\nEstimación: {puntuacion}/100\n{motivo}"
        },
    )
)

st.markdown("### 📍 Puntuaciones por nodo")

st.dataframe(
    df_mapa[
        ["nodo", "puntuacion", "motivo"]
    ].sort_values(
        "puntuacion",
        ascending=False,
    ),
    use_container_width=True,
    hide_index=True,
)

with st.expander("📋 Datos brutos de sensores públicos"):
    a, b = st.columns(2)

    with a:
        st.markdown("**Retenciones / colapso (niveles 3-4)**")
        st.text(
            "\n".join(sensores["retenciones"])
            or "Sin retenciones graves reportadas."
        )

    with b:
        st.markdown("**Incidencias y cortes**")
        st.text(
            "\n".join(sensores["incidencias"])
            or "Sin incidencias reportadas."
        )

st.caption(
    "Fuentes automáticas: Open-Meteo e Informo Madrid. "
    "La disponibilidad y frecuencia de actualización dependen "
    "de esos servicios. Verifica siempre las condiciones reales "
    "y las restricciones de circulación."
)