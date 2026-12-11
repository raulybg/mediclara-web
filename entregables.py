from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
from ics import Calendar, Event
from fpdf import FPDF

TZ_MX = ZoneInfo("America/Mexico_City")

def generar_calendario_ics(
    datos_receta: dict,
    hora_inicio: time,
    h_desayuno: time,
    h_comida: time,
    h_cena: time,
    ruta_salida: str = "tratamiento.ics"
) -> str:
    cal = Calendar()
    hoy = datetime.now(TZ_MX).date()

    for med in datos_receta.get("medicamentos", []):
        nombre = med.get("nombre_receta", "Medicamento")
        desc = med.get("indicaciones_simples", "")
        freq = med.get("frecuencia_horas")
        dias = med.get("duracion_dias") or 10
        momento = med.get("momento_dia", "normal")

        if momento == "antes_cada_alimento":
            dias_cap = min(dias, 31)
            for d in range(dias_cap):
                fecha = hoy + timedelta(days=d)
                for h_com in [h_desayuno, h_comida, h_cena]:
                    dt = datetime.combine(fecha, h_com, tzinfo=TZ_MX) - timedelta(minutes=20)
                    ev = Event(name=f"🍽️ {nombre} (Antes de comer)", begin=dt, duration=timedelta(minutes=15), description=desc)
                    cal.events.add(ev)
            continue

        if momento == "despues_desayuno":
            inicio_dt = datetime.combine(hoy, h_desayuno, tzinfo=TZ_MX) + timedelta(minutes=20)
        elif momento == "noche":
            inicio_dt = datetime.combine(hoy, time(22, 0), tzinfo=TZ_MX)
        else:
            inicio_dt = datetime.combine(hoy, hora_inicio, tzinfo=TZ_MX)

        if not freq:
            ev = Event(name=f"💊 {nombre}", begin=inicio_dt, duration=timedelta(minutes=15), description=desc)
            cal.events.add(ev)
            continue

        total_tomas = min(int((dias * 24) / freq), 60)
        for i in range(total_tomas):
            ev = Event(
                name=f"💊 {nombre}",
                begin=inicio_dt + timedelta(hours=freq * i),
                duration=timedelta(minutes=15),
                description=desc
            )
            cal.events.add(ev)

    with open(ruta_salida, "w", encoding="utf-8") as f:
        f.writelines(cal.serialize_iter())
    return ruta_salida


def generar_pdf_paciente(datos_receta: dict, cotizaciones: dict, ruta_salida: str = "guia_paciente.pdf") -> str:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_fill_color(24, 90, 157)
    pdf.rect(0, 0, 210, 28, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_y(8)
    pdf.cell(0, 10, "MediClara - Guia de Tratamiento y Precios", ln=True, align="C")
    
    pdf.set_y(32)
    pdf.set_text_color(100, 100, 100)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(0, 5, "Aviso: Esta guia facilita la lectura de tu receta. Ante cualquier duda, consulta siempre a tu medico.")
    pdf.ln(5)

    for med in datos_receta.get("medicamentos", []):
        nombre = med.get("nombre_receta", "Medicamento")
        sustancia = med.get("sustancia_activa", "")
        indicacion = med.get("indicaciones_simples", "")

        pdf.set_fill_color(242, 246, 250)
        pdf.set_draw_color(200, 215, 230)
        
        pdf.set_text_color(24, 90, 157)
        pdf.set_font("Helvetica", "B", 12)
        titulo_limpio = f"  {nombre} ({sustancia})".encode("latin-1", "replace").decode("latin-1")
        pdf.cell(0, 9, titulo_limpio, ln=True, fill=True, border="TLR")

        pdf.set_text_color(40, 40, 40)
        pdf.set_font("Helvetica", "", 10)
        ind_limpia = f"  {indicacion}".encode("latin-1", "replace").decode("latin-1")
        pdf.multi_cell(0, 6, ind_limpia, fill=True, border="LR")

        links = cotizaciones.get(nombre, [])
        if links:
            pdf.set_font("Helvetica", "B", 9)
            pdf.set_text_color(20, 120, 60)
            pdf.cell(0, 6, "  Opciones de compra (ordenadas por precio):", ln=True, fill=True, border="LR")
            pdf.set_font("Helvetica", "", 9)
            pdf.set_text_color(0, 80, 200)
            for op in links:
                tienda = f"{op['precio_texto']} - {op['tienda_titulo'][:55]}".encode("latin-1", "replace").decode("latin-1")
                pdf.cell(0, 5, f"    -> {tienda}", ln=True, link=op["url"], fill=True, border="LR")
        
        pdf.cell(0, 2, "", ln=True, fill=True, border="BLR")
        pdf.ln(4)

    if datos_receta.get("notas_generales"):
        pdf.set_text_color(180, 50, 50)
        pdf.set_font("Helvetica", "B", 10)
        notas = f"Notas importantes: {datos_receta['notas_generales']}".encode("latin-1", "replace").decode("latin-1")
        pdf.multi_cell(0, 6, notas)

    pdf.output(ruta_salida)
    return ruta_salida