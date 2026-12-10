@st.cache_data(ttl=600)
def generar_panel_madrid(
    zona_filtro, clima, lluvia_mm, cortes, atascos, fecha_hoy, hora_actual
):
  ...
  try:
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[{"google_search": {}}],
            temperature=0.2,
        ),
    )
    return response.text or ""
  except Exception as e:
    return (
        "Cuota de Gemini agotada o limitada temporalmente (429"
        " RESOURCE_EXHAUSTED). Espera unos minutos o revisa tu plan y cuota en"
        " Google AI Studio.|||"
        "Sin estimación por límite de cuota en la API de Gemini.|||"
        "Revisa el desplegable inferior con los sensores de tráfico y cortes de"
        " Madrid.|||"
        "Circula por vías principales fluidas según los sensores de tráfico.|||"
        "{}"
    )
