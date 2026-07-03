"""
Microservicio FastAPI que expone el scraper SBS SOAT (Playwright) via HTTP.
Deploy: Render.com Web Service (Docker) — plan Free.
"""
import os
import time
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Depends, Header
from pydantic import BaseModel, Field
from playwright.async_api import async_playwright, Browser

SBS_URL = "https://servicios.sbs.gob.pe/reportesoat/BusquedaPlaca"
AUTH_TOKEN = os.environ["SBS_SCRAPER_TOKEN"]  # falla al iniciar si no está seteado

_pw = None
_browser: Browser | None = None
_lock = asyncio.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _browser, _pw
    _pw = await async_playwright().start()
    _browser = await _pw.chromium.launch(headless=True)
    yield
    if _browser:
        await _browser.close()
    if _pw:
        await _pw.stop()


app = FastAPI(lifespan=lifespan)


class ScrapeIn(BaseModel):
    placa: str = Field(..., min_length=4, max_length=20)


def _auth(authorization: str = Header(...)):
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing_bearer")
    if authorization[7:] != AUTH_TOKEN:
        raise HTTPException(401, "invalid_token")


async def _consultar(page, placa: str) -> dict:
    placa = placa.upper().replace("-", "").replace(" ", "").strip()
    result = {
        "placa": placa, "aseguradora": None, "clase_vehiculo": None,
        "uso_vehiculo": None, "num_accidentes": None, "numero_poliza": None,
        "num_certificado": None, "fecha_inscripcion": None,
        "fecha_vencimiento": None, "comentario": None, "error": None,
    }
    try:
        await page.goto(SBS_URL, wait_until="networkidle", timeout=30000)
        await page.fill('#ctl00_MainBodyContent_txtPlaca', placa)
        await page.check('#ctl00_MainBodyContent_rblOpcionesSeguros_0')
        await page.click('#ctl00_MainBodyContent_btnIngresarPla')
        await page.wait_for_load_state("networkidle", timeout=30000)
        await asyncio.sleep(1)

        content = await page.content()
        if "Listado de" not in content and "Resultado de la" not in content:
            low = content.lower()
            if "no se encontr" in low or "no tiene" in low:
                result["error"] = "Sin SOAT registrado"
            else:
                result["error"] = "Sin datos (posible bloqueo reCAPTCHA)"
            return result

        rows = await page.query_selector_all('table.table-bordered tr')
        for row in rows:
            cells = await row.query_selector_all('td')
            if len(cells) >= 8:
                async def txt(c):
                    return ((await c.inner_text()) or "").strip()
                result["aseguradora"]       = await txt(cells[0])
                result["clase_vehiculo"]    = await txt(cells[1])
                result["uso_vehiculo"]      = await txt(cells[2])
                result["num_accidentes"]    = await txt(cells[3])
                result["numero_poliza"]     = await txt(cells[4])
                result["num_certificado"]   = await txt(cells[5])
                result["fecha_inscripcion"] = await txt(cells[6])
                result["fecha_vencimiento"] = await txt(cells[7])
                if len(cells) >= 9:
                    result["comentario"]    = await txt(cells[8])
                break

        if not result["aseguradora"] and not result["error"]:
            result["error"] = "No se pudieron extraer datos de la tabla"
    except Exception as e:
        result["error"] = str(e)[:300]
    return result


@app.get("/")
async def root():
    return {"service": "sbs-scraper", "status": "ok"}


@app.get("/health")
async def health():
    return {"ok": True, "ts": int(time.time()), "browser_ready": _browser is not None}


@app.post("/scrape", dependencies=[Depends(_auth)])
async def scrape(body: ScrapeIn):
    if _browser is None:
        raise HTTPException(503, "browser_not_ready")
    async with _lock:  # 1 request a la vez: SBS + reCAPTCHA no toleran paralelismo
        ctx = await _browser.new_context(
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/122.0.0.0 Safari/537.36"),
            viewport={"width": 1280, "height": 720},
            locale="es-PE",
        )
        page = await ctx.new_page()
        try:
            data = await _consultar(page, body.placa)
        finally:
            await ctx.close()
        return data
