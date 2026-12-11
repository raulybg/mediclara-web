import os
import re
import json
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image
from tavily import TavilyClient
import io

load_dotenv()
client_gemini = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
client_tavily = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))

def agente_lector(imagen_input) -> dict:
    """Agente 1: Lee la receta desde bytes o ruta de archivo."""
    if isinstance(imagen_input, bytes):
        imagen = Image.open(io.BytesIO(imagen_input))
    else:
        imagen = Image.open(imagen_input)
    
    prompt = """
    Eres un médico experto en lectura de recetas. Analiza la imagen y extrae TODOS los medicamentos.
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
          "indicaciones_simples": "Explica primero PARA QUÉ SIRVE en lenguaje sencillo y luego cómo tomarlo (ej. Sirve para controlar la acidez estomacal. Tomar 1 tableta cada 12 horas por 6 semanas)."
        }
      ],
      "notas_generales": "resumen corto o citas pendientes"
    }
    Reglas:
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
    """Busca precios en formato $123.45 o $1,234.00 y devuelve el menor."""
    coincidencias = re.findall(r"\$\s?([\d,]+(?:\.\d{1,2})?)", texto)
    precios = []
    for c in coincidencias:
        try:
            val = float(c.replace(",", ""))
            if val > 5:  # Ignorar números sueltos muy pequeños
                precios.append(val)
        except ValueError:
            pass
    return min(precios) if precios else 999999.0

def agente_cotizador(sustancia: str, gramaje: str, ciudad: str = "Guadalajara") -> list:
    """Agente 2: Busca precios en farmacias mexicanas con respaldo abierto si no hay stock."""
    palabra_clave = sustancia.lower().split()[0]
    
    def _buscar(usar_dominios: bool) -> list:
        query = f'"{sustancia}" {gramaje} precio farmacia Mexico'
        kwargs = {
            "query": query,
            "search_depth": "basic",
            "max_results": 6
        }
        if usar_dominios:
            kwargs["include_domains"] = [
                "farmaciasdesimilares.com",
                "fahorro.com",
                "farmaciasguadalajara.com",
                "farmaciasanpablo.com.mx",
                "benavides.com.mx",
                "prixz.com"
            ]
        
        resultado = client_tavily.search(**kwargs)
        encontrados = []
        for r in resultado.get("results", []):
            titulo = r.get("title", "")
            contenido = r.get("content", "")
            if palabra_clave in titulo.lower():
                precio_num = _extraer_precio(titulo + " " + contenido)
                encontrados.append({
                    "tienda_titulo": titulo,
                    "url": r.get("url"),
                    "precio_num": precio_num,
                    "precio_texto": f"${precio_num:,.2f}" if precio_num < 999999 else "Ver precio en tienda"
                })
        return encontrados

    # 1. Intento en farmacias comerciales principales
    opciones = _buscar(usar_dominios=True)
    
    # 2. Si no encontró nada (ej. Linezolid), busca en farmacias especializadas de México
    if not opciones:
        opciones = _buscar(usar_dominios=False)

    # Ordenar del más barato al más caro
    opciones.sort(key=lambda x: x["precio_num"])
    return opciones[:3]
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from ics import Calendar, Event
from fpdf import FPDF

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

    # Configurar PDF con márgenes limpios
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "MediClara - Guia de Tratamiento y Precios", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(100, 100, 100)
    pdf.cell(0, 6, f"Ciudad: {ciudad} | Esta guia facilita la lectura de tu receta.", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(5)

    for med in datos.get("medicamentos", []):
        nombre = med.get("nombre_receta", "Medicamento")
        sustancia = med.get("sustancia_activa", nombre)
        gramaje = med.get("gramaje", "")
        indicacion = med.get("indicaciones_simples", "")
        momento = med.get("momento_dia", "normal")
        
        opciones = agente_cotizador(sustancia, gramaje, ciudad=ciudad)
        
        medicamentos_web.append({
            "nombre": f"{nombre} ({sustancia})",
            "indicacion": indicacion,
            "opciones": opciones
        })

        # Título del medicamento en PDF
        pdf.set_x(10)
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(15, 118, 110) # Verde azulado
        pdf.cell(0, 8, f"{nombre} ({sustancia})".encode("latin-1", "replace").decode("latin-1"), new_x="LMARGIN", new_y="NEXT")
        
        # Indicaciones
        pdf.set_x(10)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(0, 0, 0)
        pdf.multi_cell(0, 6, indicacion.encode("latin-1", "replace").decode("latin-1"))
        pdf.ln(1)

        # Precios con enlace clickeable
        for op in opciones:
            pdf.set_x(14)
            pdf.set_font("Helvetica", "U", 9)
            pdf.set_text_color(0, 102, 204) # Azul enlace
            titulo_corto = op["tienda_titulo"][:65]
            linea = f"-> {op['precio_texto']} - {titulo_corto}"
            pdf.cell(0, 6, linea.encode("latin-1", "replace").decode("latin-1"), link=op["url"], new_x="LMARGIN", new_y="NEXT")
        
        pdf.set_text_color(0, 0, 0)
        pdf.ln(4)

        # Eventos en Calendario (.ics)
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

    if notas:
        pdf.set_x(10)
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 10)
        pdf.multi_cell(0, 6, f"Notas importantes: {notas}".encode("latin-1", "replace").decode("latin-1"))

    return medicamentos_web, notas, str(cal).encode("utf-8"), bytes(pdf.output())