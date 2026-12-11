import base64
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException

# Importa tu función principal desde test_motor.py
# Asegúrate de que procesar_receta(imagen_bytes) devuelva:
# (lista_medicamentos, notas_str, bytes_ics, bytes_pdf)
from test_motor import procesar_receta

app = FastAPI(title="MediClara Web")

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/", response_class=HTMLResponse)
async def home():
    html_path = Path("static/index.html")
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))

@app.post("/procesar")
async def procesar_imagen(
    file: UploadFile = File(...),
    ciudad: str = Form("Guadalajara"),
    hora_primera: str = Form("08:00"),
    desayuno: str = Form("08:30"),
    comida: str = Form("14:30"),
    cena: str = Form("20:30"),
):
    if not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="El archivo debe ser una imagen.")
    
    imagen_bytes = await file.read()
    
    try:
        medicamentos, notas, ics_bytes, pdf_bytes = procesar_receta(
            imagen_bytes,
            ciudad=ciudad,
            hora_primera=hora_primera,
            desayuno=desayuno,
            comida=comida,
            cena=cena,
        )
        return {
            "ok": True,
            "medicamentos": medicamentos,
            "notas": notas,
            "ics_b64": base64.b64encode(ics_bytes).decode("utf-8"),
            "pdf_b64": base64.b64encode(pdf_bytes).decode("utf-8"),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al procesar: {str(e)}")