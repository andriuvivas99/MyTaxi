import os
import json
import requests
import pandas as pd
import streamlit as st
import pydeck as pdk

from datetime import datetime
from zoneinfo import ZoneInfo
from xml.etree import ElementTree as ET

# Gemini es opcional: la aplicación también funciona sin esta librería
try:
    from google import genai
except ImportError:
    genai = None


# ============================================================
# CONFIGURACIÓN GENERAL
# ============================================================

st.set_page_config(
    page_title="Radar Taxi Madrid",
    page_icon="🚕",
    layout="wide",
    initial_sidebar_state="expanded",
)

ZONA_HORARIA = ZoneInfo("Europe/Madrid")

st.markdown(
    """
    <style>
    .main {
        background-color: #101820;
    }

    [data-testid="stAppViewContainer"] {
        background-color: #101820;
        color: #ffffff;
    }

    [data-testid="stSidebar"] {
        background-color: #17232d;
    }

    h1, h2, h3 {
        color: #f5c542;
    }

    div[data-testid="stMetric"] {
        background-color: #1d2b36;
        border: 1px solid #354653;
        padding: 12px;
        border-radius: 10px;
    }

    .aviso {
        background-color: #263746;
        border-left: 5px solid #f5c542;
        padding: 12px;
        border-radius: 5px;
        margin-bottom: 15px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# ============================================================
# ZONAS DE RADAR
# ============================================================

NODOS = [
    {
        "nombre": "Atocha",
        "lat": 40.4066,
        "lon": -3.6890,
        "tipo": "Estación",
        "factor": 1.15,
        "descripcion": "Trenes, viajeros y conexiones urbanas.",
    },
    {
        "nombre": "Chamartín",
        "lat": 40.4722,
        "lon": -3.6822,
        "tipo": "Estación",
        "factor": 1.10,
        "descripcion": "Trenes de larga distancia y Cercanías.",
    },
    {
        "nombre": "Aeropuerto T4",
        "lat": 40.4910,
        "lon": -3.5937,
        "tipo": "Aeropuerto",
        "factor": 1.30,
        "descripcion": "Llegadas y salidas de vuelos.",
    },
    {
        "nombre": "Movistar Arena",
        "lat": 40.4239,
        "lon": -3.6717,
        "tipo": "Eventos",
        "factor": 1.10,
        "descripcion": "Conciertos y eventos deportivos.",
    },
    {
        "nombre": "Gran Vía",
        "lat": 40.4200,
        "lon": -3.7058,
        "tipo": "Ocio y turismo",
        "factor": 1.20,
        "descripcion": "Hoteles, ocio, compras y turismo.",
    },
    {
        "nombre": "Bernabéu",
        "lat": 40.4531,
        "lon": -3.6883,
        "tipo": "Estadio",
        "factor": 1.15,
        "descripcion": "Partidos, visitas y eventos.",
    },
    {
        "nombre": "Metropolitano",
        "lat": 40.4362,
        "lon": -3.5995,
        "tipo": "Estadio",
        "factor": 1.05,
        "descripcion": "Partidos y grandes eventos.",
    },
]


# ============================================================
# HORA Y FECHA
# ============================================================

def obtener_hora_madrid():
    return datetime.now(ZONA_HORARIA)


# ============================================================
# CONSULTA DEL TIEMPO
# ============================================================

@st.cache_data(ttl=600, show_spinner=False)
def obtener_tiempo(lat=40.4168, lon=-3.7038):
    url = "https://api.open-meteo.com/v1/forecast"

    parametros = {
        "latitude": lat,
        "longitude": lon,
        "current": (
            "temperature_2m,"
            "relative_humidity_2m,"
            "apparent_temperature,"
            "precipitation,"
            "weather_code,"
            "wind_speed_10m"
        ),
        "timezone": "Europe/Madrid",
    }

    try:
        respuesta = requests.get(
            url,
            params=parametros,
            timeout=12,
        )
        respuesta.raise_for_status()

        datos = respuesta.json()
        actual = datos.get("current", {})

        return {
            "temperatura": actual.get("temperature_2m"),
            "sensacion": actual.get("apparent_temperature"),
            "humedad": actual.get("relative_humidity_2m"),
            "lluvia": actual.get("precipitation"),
            "viento": actual.get("wind_speed_10m"),
            "codigo": actual.get("weather_code"),
            "error": None,
        }

    except Exception as error:
        return {
            "temperatura": None,
            "sensacion": None,
            "humedad": None,
            "lluvia": None,
            "viento": None,
            "codigo": None,
            "error": str(error),
        }


def describir_tiempo(codigo):
    if codigo is None:
        return "Información meteorológica no disponible"

    codigo = int(codigo)

    if codigo == 0:
        return "Despejado"
    elif codigo in [1, 2, 3]:
        return "Parcialmente nuboso o nublado"
    elif codigo in [45, 48]:
        return "Niebla"
    elif codigo in [51, 53, 55, 56, 57]:
        return "Llovizna"
    elif codigo in [61, 63, 65, 66, 67]:
        return "Lluvia"
    elif codigo in [71, 73, 75, 77]:
        return "Nieve"
    elif codigo in [80, 81, 82]:
        return "Chubascos"
    elif codigo in [95, 96, 99]:
        return "Tormenta"
    else:
        return "Condiciones variables"


# ============================================================
# INCIDENCIAS DE TRÁFICO OPCIONALES
# ============================================================

@st.cache_data(ttl=300, show_spinner=False)
def obtener_incidencias(url):
    """
    Lee un XML si se configura una URL compatible.

    La URL se puede guardar en Streamlit Secrets con el nombre:
    INFORMO_URL

    Si no se configura, la aplicación continúa funcionando.
    """

    if not url:
        return {
            "total": 0,
            "incidencias": [],
            "error": "No se ha configurado una fuente XML de tráfico.",
        }

    try:
        respuesta = requests.get(url, timeout=15)
        respuesta.raise_for_status()

        raiz = ET.fromstring(respuesta.content)

        incidencias = []

        for elemento in raiz.iter():
            texto = " ".join(
                parte.strip()
                for parte in elemento.itertext()
                if parte and parte.strip()
            )

            if texto and len(texto) > 15:
                incidencias.append(texto[:350])

        # Evita mostrar demasiados elementos repetidos
        incidencias = list(dict.fromkeys(incidencias))

        return {
            "total": len(incidencias),
            "incidencias": incidencias[:30],
            "error": None,
        }

    except Exception as error:
        return {
            "total": 0,
            "incidencias": [],
            "error": str(error),
        }


# ============================================================
# PUNTUACIÓN ORIENTATIVA DE LOS NODOS
# ============================================================

def calcular_puntuacion(nodo, hora, tiempo):
    """
    Calcula una puntuación heurística de oportunidad.

    No representa demanda real ni datos privados de aplicaciones
    de movilidad. Es una estimación basada en horario, zona y tiempo.
    """

    puntuacion = 35.0

    hora_numero = hora.hour
    dia_semana = hora.weekday()

    # Factor propio de cada zona
    puntuacion *= nodo["factor"]

    # Franjas horarias orientativas
    if 6 <= hora_numero < 10:
        puntuacion += 18

    elif 10 <= hora_numero < 13:
        puntuacion += 8

    elif 13 <= hora_numero < 16:
        puntuacion += 10

    elif 16 <= hora_numero < 20:
        puntuacion += 20

    elif 20 <= hora_numero < 24:
        puntuacion += 18

    elif 0 <= hora_numero < 5:
        puntuacion += 12

    # Diferencias por tipo de día
    if dia_semana >= 5:
        if nodo["tipo"] in ["Ocio y turismo", "Eventos", "Estadio"]:
            puntuacion += 12
        else:
            puntuacion += 4

    # Ajustes por tipo de nodo
    if nodo["tipo"] == "Aeropuerto":
        if hora_numero in list(range(5, 10)) + list(range(17, 23)):
            puntuacion += 10

    elif nodo["tipo"] == "Estación":
        if 6 <= hora_numero <= 10 or 17 <= hora_numero <= 21:
            puntuacion += 8

    elif nodo["tipo"] == "Ocio y turismo":
        if 12 <= hora_numero <= 23:
            puntuacion += 10

    # Ajuste meteorológico orientativo
    lluvia = tiempo.get("lluvia")

    if lluvia is not None and lluvia > 0:
        puntuacion += min(float(lluvia) * 5, 12)

    temperatura = tiempo.get("temperatura")

    if temperatura is not None:
        if temperatura >= 32 or temperatura <= 3:
            puntuacion += 5

    # Limitar el resultado
    puntuacion = max(0, min(100, round(puntuacion)))

    if puntuacion >= 75:
        nivel = "Alto"
    elif puntuacion >= 55:
        nivel = "Medio"
    else:
        nivel = "Bajo"

    return puntuacion, nivel


def generar_datos_nodos(hora, tiempo):
    resultados = []

    for nodo in NODOS:
        puntuacion, nivel = calcular_puntuacion(
            nodo,
            hora,
            tiempo,
        )

        resultados.append(
            {
                "Zona": nodo["nombre"],
                "Tipo": nodo["tipo"],
                "Puntuación": puntuacion,
                "Nivel": nivel,
                "Latitud": nodo["lat"],
                "Longitud": nodo["lon"],
                "Descripción": nodo["descripcion"],
            }
        )

    resultados.sort(
        key=lambda elemento: elemento["Puntuación"],
        reverse=True,
    )

    return resultados


# ============================================================
# CONFIGURACIÓN DE GEMINI
# ============================================================

def obtener_clave_gemini():
    clave = ""

    try:
        clave = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        pass

    clave = clave or os.getenv("GEMINI_API_KEY", "")

    return clave


def obtener_cliente_gemini():
    clave = obtener_clave_gemini()

    if not clave or genai is None:
        return None

    try:
        return genai.Client(api_key=clave)
    except Exception:
        return None


# ============================================================
# ANÁLISIS CON GEMINI
# ============================================================

def generar_analisis_ia(cliente, hora, tiempo, nodos, incidencias):
    if cliente is None:
        return None, "Gemini no está configurado."

    datos_para_ia = {
        "hora_madrid": hora.strftime("%d/%m/%Y %H:%M"),
        "tiempo": tiempo,
        "zonas": nodos,
        "incidencias": incidencias[:10],
    }

    prompt = f"""
Eres un asistente de análisis para profesionales del taxi
que trabajan en Madrid.

Analiza los datos que te proporciono y redacta un informe breve,
práctico y prudente.

DATOS:
{json.dumps(datos_para_ia, ensure_ascii=False, default=str)}

Organiza la respuesta con estos apartados:

1. RESUMEN DE LA SITUACIÓN
Explica brevemente el contexto.

2. ZONAS A VIGILAR
Comenta las tres zonas con mayor puntuación y por qué podrían
ser interesantes.

3. RECOMENDACIÓN OPERATIVA
Sugiere cómo organizar la búsqueda de servicios sin asegurar
que exista demanda real.

4. TRÁFICO Y METEOROLOGÍA
Comenta los posibles efectos del tiempo y las incidencias
disponibles.

5. AVISO
Aclara que las puntuaciones son estimaciones orientativas y
no datos reales de solicitudes de taxi.

No inventes eventos, vuelos, trenes, atascos ni cifras.
Si no hay información suficiente, dilo claramente.
"""

    try:
        respuesta = cliente.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )

        texto = getattr(respuesta, "text", None)

        if texto:
            return texto, None

        return None, "Gemini no ha devuelto texto."

    except Exception as error:
        return None, str(error)


# ============================================================
# MAPA
# ============================================================

def construir_mapa(datos):
    dataframe = pd.DataFrame(datos)

    if dataframe.empty:
        return None

    capas = pdk.Layer(
        "ScatterplotLayer",
        data=dataframe,
        get_position="[Longitud, Latitud]",
        get_radius=350,
        get_fill_color="""
            [255 - Puntuación * 1.5,
             80 + Puntuación,
             60,
             190]
        """,
        get_line_color=[255, 255, 255, 180],
        line_width_min_pixels=1,
        pickable=True,
        auto_highlight=True,
    )

    etiquetas = pdk.Layer(
        "TextLayer",
        data=dataframe,
        get_position="[Longitud, Latitud]",
        get_text="Zona",
        get_size=14,
        get_color=[255, 255, 255, 255],
        get_pixel_offset=[0, -25],
        get_text_anchor='"middle"',
        get_alignment_baseline='"bottom"',
    )

    vista = pdk.ViewState(
        latitude=40.4168,
        longitude=-3.7038,
        zoom=10.5,
        pitch=0,
    )

    return pdk.Deck(
        layers=[capas, etiquetas],
        initial_view_state=vista,
        tooltip={
            "html": (
                "<b>{Zona}</b><br/>"
                "Tipo: {Tipo}<br/>"
                "Puntuación: {Puntuación}/100<br/>"
                "Nivel: {Nivel}<br/>"
                "{Descripción}"
            ),
            "style": {
                "backgroundColor": "#17232d",
                "color": "white",
            },
        },
        map_style="light",
    )


# ============================================================
# INICIO DE LA APLICACIÓN
# ============================================================

st.title("🚕 Radar Taxi Madrid")

st.markdown(
    """
    <div class="aviso">
    Panel orientativo de zonas de interés para el taxi en Madrid.
    Las puntuaciones son estimaciones y no representan solicitudes
    reales de pasajeros.
    </div>
    """,
    unsafe_allow_html=True,
)

hora_actual = obtener_hora_madrid()

# ------------------------------------------------------------
# BARRA LATERAL
# ------------------------------------------------------------

with st.sidebar:
    st.header("⚙️ Configuración")

    st.write("**Hora de Madrid**")
    st.write(hora_actual.strftime("%d/%m/%Y — %H:%M:%S"))

    st.divider()

    st.subheader("Actualización")

    intervalo = st.selectbox(
        "Frecuencia de actualización",
        options=[1, 2, 5, 10, 15],
        index=2,
        format_func=lambda x: f"Cada {x} minutos",
    )

    st.caption(
        "La información meteorológica y las incidencias "
        "se almacenan temporalmente en caché."
    )

    st.divider()

    st.subheader("Inteligencia artificial")

    clave_configurada = bool(obtener_clave_gemini())

    if clave_configurada:
        st.success("Clave de Gemini detectada")
    else:
        st.info(
            "Gemini no está configurado. "
            "El radar local seguirá funcionando."
        )

    st.divider()

    if st.button("🔄 Actualizar datos ahora", use_container_width=True):
        st.cache_data.clear()
        st.rerun()


# ------------------------------------------------------------
# CARGA DE DATOS
# ------------------------------------------------------------

with st.spinner("Consultando información de Madrid..."):
    tiempo = obtener_tiempo()

    try:
        url_informo = st.secrets.get("INFORMO_URL", "")
    except Exception:
        url_informo = os.getenv("INFORMO_URL", "")

    incidencias = obtener_incidencias(url_informo)

    datos_nodos = generar_datos_nodos(
        hora_actual,
        tiempo,
    )


# ============================================================
# RESUMEN METEOROLÓGICO
# ============================================================

st.subheader("🌤️ Situación meteorológica")

if tiempo["error"]:
    st.warning(
        "No se ha podido consultar el tiempo en este momento."
    )
else:
    col1, col2, col3, col4, col5 = st.columns(5)

    with col1:
        valor = tiempo["temperatura"]
        st.metric(
            "Temperatura",
            f"{valor} °C" if valor is not None else "N/D",
        )

    with col2:
        valor = tiempo["sensacion"]
        st.metric(
            "Sensación",
            f"{valor} °C" if valor is not None else "N/D",
        )

    with col3:
        valor = tiempo["lluvia"]
        st.metric(
            "Precipitación",
            f"{valor} mm" if valor is not None else "N/D",
        )

    with col4:
        valor = tiempo["viento"]
        st.metric(
            "Viento",
            f"{valor} km/h" if valor is not None else "N/D",
        )

    with col5:
        st.metric(
            "Estado",
            describir_tiempo(tiempo["codigo"]),
        )


# ============================================================
# RESUMEN DE OPORTUNIDADES
# ============================================================

st.divider()
st.subheader("📡 Radar de oportunidades")

mejores = datos_nodos[:3]

col1, col2, col3 = st.columns(3)

for columna, nodo in zip([col1, col2, col3], mejores):
    with columna:
        st.metric(
            nodo["Zona"],
            f'{nodo["Puntuación"]}/100',
            nodo["Nivel"],
        )


# ============================================================
# MAPA
# ============================================================

st.divider()
st.subheader("🗺️ Mapa de zonas de interés")

st.caption(
    "Los círculos representan puntuaciones orientativas, "
    "no mediciones de demanda en tiempo real."
)

mapa = construir_mapa(datos_nodos)

if mapa is not None:
    st.pydeck_chart(
        mapa,
        use_container_width=True,
    )


# ============================================================
# TABLA DE ZONAS
# ============================================================

st.divider()
st.subheader("📊 Clasificación de zonas")

df = pd.DataFrame(datos_nodos)

df_mostrar = df[
    [
        "Zona",
        "Tipo",
        "Puntuación",
        "Nivel",
        "Descripción",
    ]
].copy()

st.dataframe(
    df_mostrar,
    use_container_width=True,
    hide_index=True,
)


# ============================================================
# INCIDENCIAS DE TRÁFICO
# ============================================================

st.divider()
st.subheader("🚧 Incidencias de tráfico")

if incidencias["error"]:
    st.info(
        "No hay una fuente XML de tráfico configurada o no "
        "se ha podido consultar. El resto del radar funciona "
        "con normalidad."
    )
else:
    st.metric(
        "Incidencias encontradas en el XML",
        incidencias["total"],
    )

    if incidencias["incidencias"]:
        for incidencia in incidencias["incidencias"]:
            st.write(f"• {incidencia}")
    else:
        st.write("No se han encontrado incidencias en el XML.")


# ============================================================
# INFORME DE GEMINI
# ============================================================

st.divider()
st.subheader("🤖 Análisis inteligente")

cliente = obtener_cliente_gemini()

if cliente is None:
    st.info(
        "Para activar el análisis con Gemini, añade tu clave "
        "GEMINI_API_KEY en los Secrets de Streamlit Cloud. "
        "No compartas esa clave en el chat."
    )

else:
    if st.button(
        "🧠 Generar análisis de Madrid",
        use_container_width=True,
    ):
        with st.spinner("Gemini está analizando la situación..."):
            informe, error_ia = generar_analisis_ia(
                cliente,
                hora_actual,
                tiempo,
                datos_nodos,
                incidencias["incidencias"],
            )

        if error_ia:
            st.error(
                "No se ha podido generar el análisis: "
                + error_ia
            )

        elif informe:
            st.markdown(informe)


# ============================================================
# DATOS Y AVISOS
# ============================================================

st.divider()

with st.expander("ℹ️ Cómo funciona el radar"):
    st.markdown(
        """
        **Puntuaciones**

        Las puntuaciones se calculan mediante reglas orientativas
        que consideran el horario, el día de la semana, el tipo
        de zona y algunas condiciones meteorológicas.

        **Fuentes**

        - Meteorología: Open-Meteo.
        - Tráfico: fuente XML opcional, si se configura.
        - Análisis: Gemini, si se configura una clave válida.
        - Zonas: ubicaciones de referencia introducidas en la app.

        **Limitaciones**

        Este radar no recibe datos privados de Uber, Cabify,
        Bolt, emisoras de taxi, solicitudes de clientes ni
        ocupación real de las paradas.

        No garantiza que haya servicios disponibles en una zona.
        Comprueba siempre la situación real antes de desplazarte.
        """
    )

st.caption(
    f"Radar Taxi Madrid · Última actualización de pantalla: "
    f"{hora_actual.strftime('%d/%m/%Y %H:%M:%S')} · "
    f"Zona horaria: Europe/Madrid"
)