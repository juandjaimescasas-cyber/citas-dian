"""
Revisa si hay citas de la DIAN disponibles para:
Agendar cita > Persona Natural > Videoatención > Devoluciones
y avisa al celular por ntfy cuando las hay.

Si al elegir "Devoluciones" sale el mensaje
"No se encontraron especialidades relacionadas..." = no hay citas.
Si NO sale = hay citas -> aviso.
"""

import os
import re
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://agendamiento.dian.gov.co/"
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
MANUAL = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"

PASOS = [
    ("Agendar cita", r"Agendar\s+cita"),
    ("Persona Natural", r"Persona\s+Natural"),
    ("Videoatención", r"Video\s*atenci[oó]n"),
    ("Devoluciones", r"Devoluciones"),
]
SIN_CITAS = r"No se encontraron especialidades"

OUT = Path("capturas")
OUT.mkdir(exist_ok=True)


def avisar(titulo: str, mensaje: str, prioridad: str = "default") -> None:
    if not NTFY_TOPIC:
        print("(sin NTFY_TOPIC, no se envía aviso)")
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=mensaje.encode("utf-8"),
        headers={"Title": titulo.encode("utf-8"), "Click": URL, "Priority": prioridad},
    )
    urllib.request.urlopen(req, timeout=20)
    print("Aviso enviado:", titulo)


def captura(page, nombre: str) -> None:
    try:
        page.screenshot(path=str(OUT / f"{nombre}.png"), full_page=True)
        (OUT / f"{nombre}.txt").write_text(page.inner_text("body"), encoding="utf-8")
    except Exception as e:
        print("No se pudo guardar captura:", e)


def clic(page, patron: str) -> bool:
    loc = page.get_by_text(re.compile(patron, re.I))
    for i in range(loc.count()):
        el = loc.nth(i)
        if el.is_visible():
            el.click()
            return True
    return False


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            locale="es-CO",
            timezone_id="America/Bogota",
            viewport={"width": 1280, "height": 1000},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        )
        context.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
        page = context.new_page()

        # Registro de la red, para diagnosticar bloqueos
        red = []
        page.on("response", lambda r: red.append(f"{r.status} {r.url}"))
        page.on("requestfailed", lambda r: red.append(f"FALLÓ {r.url} {r.failure}"))
        page.on("console", lambda m: red.append(f"CONSOLA {m.type}: {m.text}"))

        cargo = False
        for intento in range(1, 2):
            try:
                page.goto(URL, wait_until="domcontentloaded", timeout=90_000)
                page.get_by_text(re.compile(PASOS[0][1], re.I)).first.wait_for(timeout=600_000)  # hasta 10 min
                cargo = True
                break
            except Exception as e:
                print(f"Intento {intento}: la página no terminó de cargar ({type(e).__name__})")
        captura(page, "00_inicio")
        (OUT / "red.txt").write_text("\n".join(red), encoding="utf-8")
        if not cargo:
            if MANUAL:
                avisar("Citas DIAN: la página no carga",
                       "Esperó 10 minutos y no cargó. Descarga las capturas (red.txt).")
            browser.close()
            return 1

        for i, (nombre, patron) in enumerate(PASOS, start=1):
            try:
                page.get_by_text(re.compile(patron, re.I)).first.wait_for(timeout=120_000)
            except Exception:
                pass
            if not clic(page, patron):
                print(f"Paso {i}: no encontré '{nombre}'")
                captura(page, f"{i:02d}_FALLO_{nombre}")
                if MANUAL:
                    avisar("Citas DIAN: ajustar script",
                           f"No encontré '{nombre}'. Descarga las capturas.")
                (OUT / "red.txt").write_text("\n".join(red), encoding="utf-8")
                browser.close()
                return 1
            page.wait_for_timeout(3000)
            captura(page, f"{i:02d}_{nombre}")
            print(f"Paso {i}: OK ({nombre})")

        # Esperar a ver si sale el mensaje de "no hay citas"
        sin_citas = False
        try:
            page.get_by_text(re.compile(SIN_CITAS, re.I)).first.wait_for(timeout=60_000)
            sin_citas = True
        except Exception:
            pass
        captura(page, "99_resultado")
        (OUT / "red.txt").write_text("\n".join(red), encoding="utf-8")
        browser.close()

    if sin_citas:
        print("Sin citas disponibles por ahora.")
        if MANUAL:
            avisar("Citas DIAN: prueba OK", "El script funciona. Por ahora no hay citas.")
        return 0

    print("¡HAY CITAS DISPONIBLES!")
    avisar("¡Hay citas DIAN disponibles!",
           "Entra ya: Agendar cita > Persona Natural > Videoatención > Devoluciones.",
           prioridad="urgent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
