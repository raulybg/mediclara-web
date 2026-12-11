import streamlit as st
import os
from PIL import Image
from datetime import datetime
from test_motor import agente_lector, agente_cotizador
from entregables import generar_calendario_ics, generar_pdf_paciente

st.set_page_config(page_title="MediClara", page_icon="💊", layout="centered")

st.title("💊 MediClara")
st.markdown("Sube la foto de tu receta médica y obtén al instante una **guía clara**, **precios ordenados** y tu **calendario de alarmas**.")

archivo_subido = st.file_uploader("Sube la foto de tu receta (JPG o PNG)", type=["jpg", "jpeg", "png"])
ciudad = st.text_input("Tu ciudad (para buscar farmacias cercanas)", value="Guadalajara")

with st.expander("⏰ Personaliza tus horarios de comida y primera toma", expanded=True):
    c1, c2, c3, c4 = st.columns(4)
    hora_inicio = c1.time_input("Primera toma", value=datetime.strptime("08:00", "%H:%M").time())
    h_desayuno = c2.time_input("Desayuno", value=datetime.strptime("09:00", "%H:%M").time())
    h_comida = c3.time_input("Comida", value=datetime.strptime("14:30", "%H:%M").time())
    h_cena = c4.time_input("Cena", value=datetime.strptime("20:30", "%H:%M").time())

if archivo_subido is not None:
    st.image(Image.open(archivo_subido), caption="Receta cargada", use_container_width=True)

if st.button("🚀 Analizar y Cotizar Receta", type="primary", use_container_width=True):
    if archivo_subido is None:
        st.warning("Por favor sube primero la foto de una receta.")
    else:
        ruta_temp = "temp_receta.jpg"
        with open(ruta_temp, "wb") as f:
            f.write(archivo_subido.getbuffer())

        with st.status("🤖 Trabajando en tu receta...", expanded=True) as status:
            st.write("🔍 **Agente Lector:** Leyendo medicamentos, dosis y para qué sirven...")
            datos_receta = agente_lector(ruta_temp)
            
            st.write("💰 **Agente Cotizador:** Buscando y ordenando precios más baratos...")
            cotizaciones = {}
            for med in datos_receta.get("medicamentos", []):
                nombre = med.get("nombre_receta")
                sustancia = med.get("sustancia_activa", "")
                gramaje = med.get("gramaje") or ""
                if sustancia:
                    cotizaciones[nombre] = agente_cotizador(sustancia, gramaje, ciudad)
            
            st.write("📦 **Agente Empaquetador:** Creando tu guía en PDF y tu calendario de alarmas...")
            ruta_pdf = generar_pdf_paciente(datos_receta, cotizaciones, "guia_paciente.pdf")
            ruta_ics = generar_calendario_ics(datos_receta, hora_inicio, h_desayuno, h_comida, h_cena, "tratamiento.ics")
            
            # Guardar todo en session_state para que no se borre al descargar
            st.session_state["datos_receta"] = datos_receta
            st.session_state["cotizaciones"] = cotizaciones
            with open(ruta_pdf, "rb") as f_pdf:
                st.session_state["pdf_bytes"] = f_pdf.read()
            with open(ruta_ics, "rb") as f_ics:
                st.session_state["ics_bytes"] = f_ics.read()
                
            status.update(label="✅ ¡Listo! Tus archivos están preparados.", state="complete", expanded=False)

        if os.path.exists(ruta_temp):
            os.remove(ruta_temp)

# Mostrar resultados si ya existen en session_state
if "datos_receta" in st.session_state:
    st.divider()
    st.subheader("📥 Descarga tus entregables")

    col1, col2 = st.columns(2)
    with col1:
        st.download_button(
            label="📄 Descargar Guía y Precios (PDF)",
            data=st.session_state["pdf_bytes"],
            file_name="guia_paciente.pdf",
            mime="application/pdf",
            use_container_width=True
        )
    with col2:
        st.download_button(
            label="📅 Descargar Alarmas (.ics)",
            data=st.session_state["ics_bytes"],
            file_name="tratamiento.ics",
            mime="text/calendar",
            use_container_width=True
        )

    st.divider()
    st.subheader("📋 Vista rápida de tu tratamiento")
    for med in st.session_state["datos_receta"].get("medicamentos", []):
        with st.expander(f"💊 {med['nombre_receta']} ({med.get('sustancia_activa', '')})"):
            st.write(f"**Indicaciones:** {med.get('indicaciones_simples', 'Consultar con médico')}")
            links = st.session_state["cotizaciones"].get(med["nombre_receta"], [])
            if links:
                st.write("**Opciones encontradas (más baratas primero):**")
                for op in links:
                    st.markdown(f"- **{op['precio_texto']}** | [{op['tienda_titulo']}]({op['url']})")
            else:
                st.write("No se encontraron enlaces directos en línea.")