from datetime import datetime
import json
import xml.etree.ElementTree as ET
from google import genai
from google.genai import types
import pandas as pd
import pydeck as pdk
import pytz
import requests
import streamlit as st
from streamlit_autorefresh import st_autorefresh

# ==========================================
# 1. CONFIGURACIÓN Y AUTO-REFRESCO (5 MIN)
# ==========================================
st.set_page_config(
    page_title="Radar Taxi Madrid",
    page_icon="🚕",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Actualización automática cada 5 minutos (300.000 ms)
st_autorefresh(interval=300000, key="radar_taxi_madrid_5min")

st.markdown(
    """
    <style>
    .stApp {
        background-color: #0d1117;
        color: #f0f6fc;
    }
    .panel-card {
        background-color: #161b22;
        border: 1px solid #30363d;
        border-radius: 12px;
        padding: 16px;
        margin-bottom: 14px;
        font-size: 15px;
        line-height: 1.5;
    }
    .avoid-card {
        background-color: #261417;
        border: 1px solid #6e272e;
        border-left: 6px solid #f85149;
        border-radius: 12px;
        padding: 16px;
        margin-bottom: 14px;
        font-size: 15px;
        line-height: 1.5;
    }
    .enter-card {
        background-color: #102419;
        border: 1px solid #1f5c38;
        border-left: 6px solid #3fb950;
        border-radius: 12px;
        padding: 16px;
        margin-bottom: 14px;
        font-size: 15px;
        line-height: 1.5;
    }
    .badge-info {
        background-color: #1f2937;
        border: 1px solid #374151;
        border-radius: 10px;
        padding: 12px 16px;
        margin-bottom: 16px;
    }
    </style>
""",
    unsafe_allow_html=True,
)

# ==========================================
# 2. CLAVE DE API DE GEMINI
# ==========================================
GEMINI_API_KEY = st.secrets.get("GEMINI_API_KEY", "")
if not GEMINI_API_KEY:
    st.error(
        "Falta configurar GEMINI_API_KEY en Streamlit Secrets (o en el entorno)."
    )
    st.stop()

client = genai.Client(api_key=GEMINI_API_KEY)

# Coordenadas fijas de referencia en Madrid para el mapa de nodos
NODOS_BASE = [
    {
        "nodo": "Chamartín",
        "lat": 40.4721,
        "lon": -3.6826,
        "base": 65,
        "motivo": "Estación AVE/Cercanías y acceso norte",
    },
    {
        "nodo": "Atocha",
        "lat": 40.4065,
        "lon": -3.6896,
        "base": 62,
        "motivo": "Nodo ferroviario y enlace centro/sur",
    },
    {
        "nodo": "Barajas T4",
        "lat": 40.4918,
        "lon": -3.5934,
        "base": 70,
        "motivo": "Llegadas aéreas y terminales",
    },
    {
        "nodo": "Movistar Arena",
        "lat": 40.4239,
        "lon": -3.6718,
        "base": 50,
        "motivo": "Conciertos/deporte y entorno Goya",
    },
    {
        "nodo": "Gran Vía",
        "lat": 40.4203,
        "lon": -3.7058,
        "base": 58,
        "motivo": "Teatros, cines y ocio centro",
    },
    {
        "nodo": "Bernabéu",
        "lat": 40.4531,
        "lon": -3.6883,
        "base": 52,
        "motivo": "Eventos deportivos y eje Castellana",
    },
    {
        "nodo": "Metropolitano",
        "lat": 40.4362,
        "lon": -3.5995,
        "base": 48,
        "motivo": "Eventos este y acceso M-40",
    },
]


# ==========================================
# 3. SENSORES DE TRÁFICO Y CLIMA EN VIVO
# ==========================================
@st.cache_data(ttl=280)
def obtener_sensores_madrid():
    clima_str = "Clima no disponible"
    lluvia_mm = 0.0
    try:
        r = requests.get(
            "https://api.open-meteo.com/v1/forecast?latitude=40.4168&longitude=-3.7038&current=temperature_2m,precipitation,rain&timezone=Europe%2FMadrid",
            timeout=8,
        )
        r.raise_for_status()
        actual = r.json().get("current", {})
        temp = actual.get("temperature_2m", "?")
        lluvia_raw = actual.get("rain", actual.get("precipitation", 0))
        lluvia_mm = float(lluvia_raw or 0)
        clima_str = f"{temp} °C | Lluvia: {lluvia_mm} mm"
    except Exception as e:
        clima_str = f"No disponible ({e})"

    cortes_lista = []
    try:
        res = requests.get(
            "https://informo.madrid.es/informo/tmadrid/incid_aytomadrid.xml",
            timeout=10,
        )
        res.raise_for_status()
        root = ET.fromstring(res.content)
        for inc in root.findall(".//Incidencia")[:20]:
            tipo = (
                inc.find("tipo").text
                if inc.find("tipo") is not None and inc.find("tipo").text
                else "Incidencia"
            )
            calle = (
                inc.find("nom_calle").text
                if inc.find("nom_calle") is not None
                and inc.find("nom_calle").text
                else ""
            )
            desc = (
                inc.find("descripcion").text
                if inc.find("descripcion") is not None
                and inc.find("descripcion").text
                else ""
            )
            if calle or desc:
                cortes_lista.append(f"- [{tipo}] {calle}: {desc}")
    except Exception as e:
        cortes_lista.append(f"- Error leyendo incidencias: {e}")

    atascos_lista = []
    try:
        res = requests.get(
            "https://informo.madrid.es/informo/tmadrid/pm.xml", timeout=12
        )
        res.raise_for_status()
        root = ET.fromstring(res.content)
        for pm in root.findall(".//pm"):
            nivel = pm.find("nivelServicio")
            desc = pm.find("descripcion")
            if (
                nivel is not None
                and nivel.text in ["3", "4"]
                and desc is not None
                and desc.text
            ):
                estado = "COLAPSO" if nivel.text == "4" else "RETENCIÓN"
                atascos_lista.append(f"- [{estado}] {desc.text}")
    except Exception as e:
        atascos_lista.append(f"- Error leyendo sensores de tráfico: {e}")

    cortes_str = (
        "\n".join(cortes_lista)
        if cortes_lista
        else "Sin incidencias o cortes reportados."
    )
    atascos_str = (
        "\n".join(atascos_lista[:20])
        if atascos_lista
        else "Sin retenciones graves (niveles 3-4) reportadas."
    )
    return clima_str, lluvia_mm, cortes_str, atascos_str


# ==========================================
# 4. ANÁLISIS CON GOOGLE SEARCH Y SALIDAS DE EVENTOS
# ==========================================
@st.cache_data(ttl=280)
def generar_panel_madrid(
    zona_filtro, clima, lluvia_mm, cortes, atascos, fecha_hoy, hora_actual
):
    prompt = f"""
    Eres un asistente operativo de movilidad urbana en Madrid para un conductor de taxi.
    Fecha actual: {fecha_hoy} | Hora local exacta: {hora_actual} | Clima: {clima}
    Zona prioritaria seleccionada: {zona_filtro}

    DATOS DE TRÁFICO Y CORTES EN MADRID:
    [Incidencias y cortes]
    {cortes}

    [Sensores con retención o colapso]
    {atascos}

    INSTRUCCIONES:
    1. Usa Google Search para consultar información pública actual de HOY ({fecha_hoy}) sobre:
       - Conciertos, espectáculos, musicales en Gran Vía, cines/teatros, partidos o eventos en Madrid (Movistar Arena, Gran Vía, estadios, auditorios, salas/discotecas, etc.), incluyendo su HORA DE INICIO y la HORA ESTIMADA DE SALIDA del público (calculada según la duración habitual del evento o la hora de cierre/salida).
       - Llegadas y retrasos de vuelos en Aena Madrid-Barajas (T1-T4).
       - Estado de trenes y Cercanías en Adif Madrid Chamartín y Madrid Atocha (retrasos, alteraciones o incidencias).
       - Incidencias o alteraciones de líneas en EMT Madrid.
    2. Para cada evento relevante en Madrid, indica SIEMPRE: evento/recinto, hora de inicio, HORA ESTIMADA DE SALIDA (ej. ~22:00-22:15 h) y si sale pronto, ya está saliendo o sale más tarde respecto a la hora actual ({hora_actual}). Descarta eventos que se celebren fuera de Madrid.
    3. NO tienes acceso a búsquedas privadas de usuarios ni a tarifas/mapas internos de VTC ni a despachos de radioemisoras. NO inventes tarifas de VTC ni datos de emisoras; basa cualquier estimación de presión de demanda en retrasos, cortes/incidencias, clima o salidas de eventos.
    4. Responde en español, claro y breve, dividido EXACTAMENTE en 5 bloques separados por el delimitador '|||' (sin encabezados adicionales fuera de los bloques):

    BLOQUE 1: Eventos con HORA ESTIMADA DE SALIDA (comparada con {hora_actual}) y picos de demanda en Aena, Adif/Cercanías, EMT y clima.
    |||
    BLOQUE 2: Estimación de presión de demanda por incidencias (retrasos ferroviarios/aéreos, incidencias EMT, cortes/tráfico o clima; sin inventar datos privados de VTC o emisoras).
    |||
    BLOQUE 3: Vías y accesos a EVITAR ahora mismo (calles, túneles o tramos con retención, colapso o cortes).
    |||
    BLOQUE 4: Por dónde ENTRAR y dónde posicionarse a la hora de salida (rutas alternativas limpias y puntos de espera recomendados).
    |||
    BLOQUE 5: Devuelve ÚNICAMENTE un objeto JSON válido con una puntuación estimada orientativa (de 20 a 95) para cada uno de estos nombres exactos: "Chamartín", "Atocha", "Barajas T4", "Movistar Arena", "Gran Vía", "Bernabéu", "Metropolitano", basándote en la lluvia ({lluvia_mm} mm), la hora ({hora_actual}), las incidencias/retrasos detectados y la proximidad a salidas de eventos. Ejemplo: {{"Chamartín": 70, "Atocha": 65, "Barajas T4": 75, "Movistar Arena": 55, "Gran Vía": 60, "Bernabéu": 50, "Metropolitano": 45}}
    """

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[{"google_search": {}}],
            temperature=0.2,
        ),
    )
    return response.text or ""


def construir_dataframe_mapa(bloque_json_str):
    puntuaciones = {}
    limpio = bloque_json_str.strip()
    if "```" in limpio:
        partes_code = limpio.split("```")
        for p in partes_code:
            p_strip = p.replace("json", "", 1).strip()
            if p_strip.startswith("{") and p_strip.endswith("}"):
                limpio = p_strip
                break
    try:
        inicio = limpio.find("{")
        fin = limpio.rfind("}")
        if inicio != -1 and fin != -1:
            puntuaciones = json.loads(limpio[inicio : fin + 1])
    except Exception:
        puntuaciones = {}

    filas = []
    for item in NODOS_BASE:
        nombre = item["nodo"]
        valor = puntuaciones.get(nombre, item["base"])
        try:
            valor_num = max(20, min(100, int(float(valor))))
        except Exception:
            valor_num = item["base"]
        filas.append({
            "nodo": nombre,
            "lat": item["lat"],
            "lon": item["lon"],
            "puntuacion": valor_num,
            "radio": valor_num * 14,
            "motivo": item["motivo"],
        })
    return pd.DataFrame(filas)


# ==========================================
# 5. INTERFAZ DEL PANEL WEB
# ==========================================
tz = pytz.timezone("Europe/Madrid")
ahora = datetime.now(tz)
fecha_hoy = ahora.strftime("%d/%m/%Y")
hora_actual = ahora.strftime("%H:%M:%S")

col_izq, col_der = st.columns([3, 1])
with col_izq:
    st.title("🚕 Radar Taxi Madrid")
    st.caption(
        f"Última carga: **{hora_actual}** ({fecha_hoy}) · Auto-refresco cada 5 min"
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

clima, lluvia_mm, cortes, atascos = obtener_sensores_madrid()

st.markdown(
    f'<div class="badge-info">🌤️ <strong>Clima actual en Madrid:</strong> {clima}</div>',
    unsafe_allow_html=True,
)

with st.spinner(
    "Consultando tráfico, clima, Aena, Adif/Cercanías, EMT y horas de salida de eventos..."
):
    raw_salida = generar_panel_madrid(
        zona, clima, lluvia_mm, cortes, atascos, fecha_hoy, hora_actual
    )
    partes = raw_salida.split("|||")

b1 = (
    partes[0].strip()
    if len(partes) > 0 and partes[0].strip()
    else "Sin datos disponibles en este ciclo."
)
b2 = (
    partes[1].strip()
    if len(partes) > 1 and partes[1].strip()
    else "Sin estimación adicional disponible."
)
b3 = (
    partes[2].strip()
    if len(partes) > 2 and partes[2].strip()
    else "Revisar incidencias y tráfico local."
)
b4 = (
    partes[3].strip()
    if len(partes) > 3 and partes[3].strip()
    else "Circular por ejes alternativos sin retenciones."
)
b5 = partes[4].strip() if len(partes) > 4 else "{}"

c1, c2 = st.columns(2)
with c1:
    st.markdown("### 🕒 Salidas de eventos y demanda potencial")
    st.markdown(f'<div class="panel-card">{b1}</div>', unsafe_allow_html=True)

with c2:
    st.markdown(
        "### 📊 Presión por incidencias (Sin datos privados VTC/emisora)"
    )
    st.markdown(f'<div class="panel-card">{b2}</div>', unsafe_allow_html=True)

c3, c4 = st.columns(2)
with c3:
    st.markdown("### ⛔ Evitar pasar por")
    st.markdown(f'<div class="avoid-card">{b3}</div>', unsafe_allow_html=True)

with c4:
    st.markdown("### ✅ Por dónde entrar y posicionarse")
    st.markdown(f'<div class="enter-card">{b4}</div>', unsafe_allow_html=True)

st.markdown("### 🗺️ Mapa de nodos con estimación orientativa")
st.caption(
    "Puntuación estimada según factores operativos y de eventos (no mide peticiones privadas de usuarios ni tarifas de VTC)."
)
df_mapa = construir_dataframe_mapa(b5)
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
vista_madrid = pdk.ViewState(
    latitude=40.435, longitude=-3.675, zoom=11.2, pitch=0
)
st.pydeck_chart(
    pdk.Deck(
        layers=[capa_nodos],
        initial_view_state=vista_madrid,
        tooltip={
            "text": "{nodo}\nEstimación: {puntuacion}/100\n{motivo}"
        },
    )
)

with st.expander("📋 Datos brutos de sensores de tráfico y cortes (Madrid)"):
    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("**Retenciones / Colapso (Nivel 3-4)**")
        st.text(atascos)
    with col_b:
        st.markdown("**Incidencias y cortes**")
        st.text(cortes)
