import os
import re
import json
import io
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image
from tavily import TavilyClient
from ics import Calendar, Event
from fpdf import FPDF
import requests

load_dotenv()
client_gemini = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
client_tavily = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))

def agente_lector(imagen_input) -> dict:
    """Agente 1: Detecta automáticamente recetas, órdenes de estudios y resultados de laboratorio."""
    if isinstance(imagen_input, bytes):
        imagen = Image.open(io.BytesIO(imagen_input))
    else:
        imagen = Image.open(imagen_input)
    
    prompt = """
    Eres un médico experto. Analiza la imagen y detecta qué contiene (puede ser una receta con medicamentos, una orden de estudios de laboratorio/imagen, un reporte de resultados de laboratorio, o una combinación).
    Devuelve ÚNICAMENTE un JSON válido con esta estructura exacta:
    {
      "medicamentos": [
        {
          "nombre_receta": "nombre corto del medicamento (sin repetir toda la instrucción)",
          "sustancia_activa": "nombre genérico principal (una sola palabra si es posible, ej. Linezolid, Paracetamol)",
          "gramaje": "ej. 500 mg",
          "frecuencia_horas": 12,
          "duracion_dias": 10,
          "momento_dia": "antes_cada_alimento | despues_desayuno | noche | normal",
          "indicaciones_simples": "Explica primero PARA QUÉ SIRVE en lenguaje sencillo y luego cómo tomarlo."
        }
      ],
      "estudios": [
        {
          "nombre_estudio": "ej. Biometría hemática completa",
          "para_que_sirve": "Explicación sencilla de qué revisa este estudio.",
          "preparacion": "ej. Ayuno de 8 horas (o 'Sin preparación especial')"
        }
      ],
      "resultados_lab": [
        {
          "parametro": "ej. Glucosa en ayuno",
          "valor": "ej. 135 mg/dL (Alto)",
          "estado": "normal | alto | bajo",
          "explicacion": "Explicación sencilla y tranquila de qué significa este resultado sin diagnosticar."
        }
      ],
      "notas_generales": "resumen corto, citas pendientes o recomendación de llevar resultados a su médico"
    }
    Reglas:
    - Si algún apartado no aplica en la imagen, deja su lista vacía [].
    - En resultados_lab, prioriza los valores fuera de rango (alto/bajo) y los más importantes.
    - Si dice 'antes de cada alimento', pon frecuencia_horas: null, duracion_dias: 31 (si dice 1 mes) y momento_dia: 'antes_cada_alimento'.
    - Si dice 'después del desayuno', pon frecuencia_horas: 24 y momento_dia: 'despues_desayuno'.
    - Si dice 'por la noche al acostarse', pon frecuencia_horas: 24 y momento_dia: 'noche'.
    - Si no dice duración, pon null.
    """
    
    response = client_gemini.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[imagen, prompt],
        config=types.GenerateContentConfig(response_mime_type="application/json")
    )
    return json.loads(response.text)

def _extraer_precio(texto: str) -> float:
    """Extrae el primer precio válido en MXN ignorando descuentos, puntos o miles extranjeros."""
    texto_limpio = re.sub(
        r"(abona|monedero|env[ií]o|ahorra\w*|msi|meses|cuota|puntos|menores a|mayores a)\s*[^.\n]{0,30}",
        " ",
        texto,
        flags=re.IGNORECASE,
    )
    # Evita cortar números con formato de miles con punto (ej. $29.999 o $74.200)
    coincidencias = re.findall(r"\$\s?([\d,]+(?:\.\d{1,2})?)(?!\.\d{3})(?!\d)", texto_limpio)
    for c in coincidencias:
        try:
            val = float(c.replace(",", ""))
            if 30.0 <= val <= 15000.0:
                return val
        except ValueError:
            pass
    return 999999.0


from urllib.parse import urlparse

def _buscar_en_google(query: str) -> list:
    """Consulta Google México vía Serper.dev."""
    url = "https://google.serper.dev/search"
    payload = {
        "q": query,
        "gl": "mx",
        "hl": "es",
        "num": 10
    }
    headers = {
        "X-API-KEY": os.getenv("SERPER_API_KEY"),
        "Content-Type": "application/json"
    }
    resp = requests.post(url, json=payload, headers=headers, timeout=10)
    resp.raise_for_status()
    return resp.json().get("organic", [])


def agente_cotizador(nombre_receta: str, sustancia: str, gramaje: str, ciudad: str = "Guadalajara") -> list:
    """Agente 2: Busca precios reales en farmacias de México sin repetir cadena."""
    palabra_clave = sustancia.lower().split()[0]

    texto_receta = nombre_receta.lower()
    presentacion = ""
    if any(p in texto_receta for p in ("jarabe", "suspension", "suspensión", "solucion", "solución")):
        presentacion = "suspension"
    elif any(p in texto_receta for p in ("tableta", "capsula", "cápsula", "comprimido")):
        presentacion = "tabletas"

    dominios_mx = (
        "farmaciasdesimilares.com",
        "fahorro.com",
        "farmaciasguadalajara.com",
        "farmaciasanpablo.com.mx",
        "benavides.com.mx",
        "prixz.com",
        "vitau.mx",
        "farmalisto.com.mx",
        "walmart.com.mx",
        "bodegaaurrera.com.mx"
    )

    # Sin ciudad en la query para que Google no favorezca solo a "Farmacias Guadalajara"
    query = f'{sustancia} {gramaje} {presentacion} precio MXN'.strip()
    resultados = _buscar_en_google(query)

    encontrados = []
    dominios_vistos = set()

    for r in resultados:
        link = r.get("link", "")
        titulo = r.get("title", "")
        snippet = r.get("snippet", "")

        # 1. Solo farmacias mexicanas
        if not any(dom in link.lower() for dom in dominios_mx):
            continue

        # 2. Exigir que la sustancia esté en el título
        if palabra_clave not in titulo.lower():
            continue

        # 3. Evitar mezclar jarabe con tabletas
        titulo_low = titulo.lower()
        if presentacion == "suspension" and any(x in titulo_low for x in ("tableta", "cápsula", "capsula", "comprimido")):
            continue
        if presentacion == "tabletas" and any(x in titulo_low for x in ("jarabe", "suspensión", "suspension", "gotas")):
            continue

        # 4. Máximo 1 resultado por farmacia (para tener variedad real)
        dominio_base = urlparse(link).netloc.replace("www.", "")
        if dominio_base in dominios_vistos:
            continue
        dominios_vistos.add(dominio_base)

        precio_num = 999999.0
        if r.get("price"):
            precio_num = _extraer_precio(str(r.get("price")))
        if precio_num == 999999.0:
            precio_num = _extraer_precio(titulo + " " + snippet)

        encontrados.append({
            "tienda_titulo": titulo,
            "url": link,
            "precio_num": precio_num,
            "precio_texto": f"${precio_num:,.2f} MXN" if precio_num < 999999 else "Ver precio en tienda",
        })

    encontrados.sort(key=lambda x: x["precio_num"])
    return encontrados[:3]


def agente_cotizador_estudios(nombre_estudio: str, ciudad: str = "Guadalajara") -> list:
    """Busca precios de estudios de laboratorio en clínicas de México vía Google."""
    dominios_lab = ("salud-digna.org", "chopo.com.mx", "olab.com.mx", "lapi.com.mx", "polanco.mx")
    query = f'{nombre_estudio} precio estudio laboratorio {ciudad}'
    resultados = _buscar_en_google(query, ciudad=ciudad)

    encontrados = []
    for r in resultados:
        link = r.get("link", "")
        if not any(dom in link.lower() for dom in dominios_lab):
            continue
        titulo = r.get("title", "")
        snippet = r.get("snippet", "")
        precio_num = _extraer_precio(titulo + " " + snippet)
        encontrados.append({
            "tienda_titulo": titulo,
            "url": link,
            "precio_num": precio_num,
            "precio_texto": f"${precio_num:,.2f} MXN" if precio_num < 999999 else "Ver precio en laboratorio",
        })

    encontrados.sort(key=lambda x: x["precio_num"])
    return encontrados[:3]

def _parse_hora(hora_str: str, default_h: int, default_m: int):
    try:
        h, m = map(int, hora_str.split(":"))
        return h, m
    except Exception:
        return default_h, default_m

def procesar_receta(
    imagen_bytes: bytes,
    ciudad: str = "Guadalajara",
    hora_primera: str = "08:00",
    desayuno: str = "08:30",
    comida: str = "14:30",
    cena: str = "20:30",
):
    """Función principal que conecta el motor con FastAPI."""
    datos = agente_lector(imagen_bytes)
    notas = datos.get("notas_generales", "")
    
    medicamentos_web = []
    cal = Calendar()
    tz_mx = ZoneInfo("America/Mexico_City")
    hoy = datetime.now(tz_mx).replace(second=0, microsecond=0)

    h_prim, m_prim = _parse_hora(hora_primera, 8, 0)
    h_des, m_des = _parse_hora(desayuno, 8, 30)
    h_com, m_com = _parse_hora(comida, 14, 30)
    h_cen, m_cen = _parse_hora(cena, 20, 30)

    # Configurar PDF
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "MediClara - Guia de Tratamiento y Precios", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(100, 100, 100)
    pdf.cell(0, 6, f"Ciudad: {ciudad} | Esta guia facilita la lectura de tu receta o estudio.", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(5)

    # --- Medicamentos ---
    for med in datos.get("medicamentos", []):
        nombre = med.get("nombre_receta", "Medicamento")
        sustancia = med.get("sustancia_activa", nombre)
        gramaje = med.get("gramaje", "")
        indicacion = med.get("indicaciones_simples", "")
        momento = med.get("momento_dia", "normal")
        
        opciones = agente_cotizador(nombre, sustancia, gramaje, ciudad=ciudad)
        
        medicamentos_web.append({
            "nombre": f"{nombre} ({sustancia})",
            "indicacion": indicacion,
            "opciones": opciones
        })

        pdf.set_x(10)
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(15, 118, 110)
        pdf.cell(0, 8, f"{nombre} ({sustancia})".encode("latin-1", "replace").decode("latin-1"), new_x="LMARGIN", new_y="NEXT")
        
        pdf.set_x(10)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(0, 0, 0)
        pdf.multi_cell(0, 6, indicacion.encode("latin-1", "replace").decode("latin-1"))
        pdf.ln(1)

        for op in opciones:
            pdf.set_x(14)
            pdf.set_font("Helvetica", "U", 9)
            pdf.set_text_color(0, 102, 204)
            titulo_corto = op["tienda_titulo"][:65]
            linea = f"-> {op['precio_texto']} - {titulo_corto}"
            pdf.cell(0, 6, linea.encode("latin-1", "replace").decode("latin-1"), link=op["url"], new_x="LMARGIN", new_y="NEXT")
        
        pdf.set_text_color(0, 0, 0)
        pdf.ln(4)

        dias = med.get("duracion_dias") or 7
        if momento == "antes_cada_alimento":
            for d in range(dias):
                base_dia = hoy + timedelta(days=d)
                for h_c, m_c in [(h_des, m_des), (h_com, m_com), (h_cen, m_cen)]:
                    toma = base_dia.replace(hour=h_c, minute=m_c) - timedelta(minutes=20)
                    e = Event()
                    e.name = f"🍽️ {nombre} (Antes de comer)"
                    e.description = indicacion
                    e.begin = toma
                    e.duration = timedelta(minutes=15)
                    cal.events.add(e)
        else:
            if momento == "despues_desayuno":
                inicio = hoy.replace(hour=h_des, minute=m_des) + timedelta(minutes=20)
                freq = 24
            elif momento == "noche":
                inicio = hoy.replace(hour=22, minute=0)
                freq = 24
            else:
                inicio = hoy.replace(hour=h_prim, minute=m_prim)
                freq = med.get("frecuencia_horas") or 24

            total_tomas = max(1, int((dias * 24) / freq))
            for i in range(total_tomas):
                e = Event()
                e.name = f"💊 {nombre}"
                e.description = indicacion
                e.begin = inicio + timedelta(hours=i * freq)
                e.duration = timedelta(minutes=15)
                cal.events.add(e)

    # --- Estudios solicitados ---
    estudios_web = []
    for est in datos.get("estudios", []):
        nombre_est = est.get("nombre_estudio", "Estudio")
        opciones_est = agente_cotizador_estudios(nombre_est, ciudad=ciudad)
        estudios_web.append({
            "nombre": nombre_est,
            "para_que_sirve": est.get("para_que_sirve", ""),
            "preparacion": est.get("preparacion", ""),
            "opciones": opciones_est
        })

    if estudios_web:
        pdf.set_x(10)
        pdf.set_font("Helvetica", "B", 13)
        pdf.set_text_color(15, 118, 110)
        pdf.cell(0, 8, "Estudios de Laboratorio Solicitados", new_x="LMARGIN", new_y="NEXT")
        for est in estudios_web:
            pdf.set_x(10)
            pdf.set_font("Helvetica", "B", 11)
            pdf.set_text_color(0, 0, 0)
            pdf.cell(0, 7, est["nombre"].encode("latin-1", "replace").decode("latin-1"), new_x="LMARGIN", new_y="NEXT")
            pdf.set_x(10)
            pdf.set_font("Helvetica", "", 9)
            pdf.multi_cell(0, 5, f"{est['para_que_sirve']} (Preparacion: {est['preparacion']})".encode("latin-1", "replace").decode("latin-1"))
            for op in est["opciones"]:
                pdf.set_x(14)
                pdf.set_font("Helvetica", "U", 9)
                pdf.set_text_color(0, 102, 204)
                pdf.cell(0, 6, f"-> {op['precio_texto']} - {op['tienda_titulo'][:60]}".encode("latin-1", "replace").decode("latin-1"), link=op["url"], new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0, 0, 0)
            pdf.ln(2)

    # --- Resultados de laboratorio ---
    resultados_lab = datos.get("resultados_lab", [])
    if resultados_lab:
        pdf.set_x(10)
        pdf.set_font("Helvetica", "B", 13)
        pdf.set_text_color(15, 118, 110)
        pdf.cell(0, 8, "Resumen de Resultados de Laboratorio", new_x="LMARGIN", new_y="NEXT")
        for res in resultados_lab:
            pdf.set_x(10)
            pdf.set_font("Helvetica", "B", 10)
            pdf.set_text_color(0, 0, 0)
            pdf.cell(0, 6, f"{res['parametro']}: {res['valor']}".encode("latin-1", "replace").decode("latin-1"), new_x="LMARGIN", new_y="NEXT")
            pdf.set_x(10)
            pdf.set_font("Helvetica", "", 9)
            pdf.multi_cell(0, 5, res["explicacion"].encode("latin-1", "replace").decode("latin-1"))
            pdf.ln(2)

    if notas:
        pdf.set_x(10)
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(0, 0, 0)
        pdf.multi_cell(0, 6, f"Notas importantes: {notas}".encode("latin-1", "replace").decode("latin-1"))

    return medicamentos_web, estudios_web, resultados_lab, notas, str(cal).encode("utf-8"), bytes(pdf.output())