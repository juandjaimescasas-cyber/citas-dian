"""
Revisa si hay citas disponibles en el agendamiento de la DIAN
(Persona natural -> Video atención) y avisa al celular por ntfy.

Versión 1: busca los botones por su texto. Guarda capturas y el texto
de cada paso en la carpeta "capturas" para poder ajustar el script.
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

# Pasos a seguir, en orden. Cada paso acepta varios textos posibles.
PASOS = [
    ["Agendar", "Agendar cita", "Agende", "Solicitar cita"],
    ["Persona natural", "Persona Natural", "Natural"],
    ["Video atención", "Video atencion", "Videoatención", "Video llamada", "Virtual"],
]

# Frases que indican que NO hay citas.
SIN_CITAS = [
    "no hay citas", "no existen citas", "sin disponibilidad", "no hay disponibilidad",
    "no se encontraron", "no hay agenda", "agotad", "no tiene disponibilidad",
]

OUT = Path("capturas")
OUT.mkdir(exist_ok=True)


def avisar(titulo: str, mensaje: str) -> None:
    if not NTFY_TOPIC:
        print("(sin NTFY_TOPIC, no se envía aviso)")
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=mensaje.encode("utf-8"),
        headers={"Title": titulo.encode("utf-8"), "Click": URL, "Priority": "high"},
    )
    urllib.request.urlopen(req, timeout=20)
    print("Aviso enviado:", titulo)


def guardar(page, nombre: str) -> str:
    page.screenshot(path=str(OUT / f"{nombre}.png"), full_page=True)
    texto = page.inner_text("body")
    (OUT / f"{nombre}.txt").write_text(texto, encoding="utf-8")
    # Lista de elementos clicables y opciones de listas, para ajustar el script.
    clicables = page.eval_on_selector_all(
        "button, a, [role=button], [onclick], li, label, option",
        "els => els.map(e => (e.tagName + ': ' + (e.innerText || e.value || '').trim()).slice(0, 120))"
        ".filter(t => t.split(': ')[1])",
    )
    (OUT / f"{nombre}_clicables.txt").write_text("\n".join(clicables), encoding="utf-8")
    return texto


def clic_por_texto(page, opciones) -> bool:
    for txt in opciones:
        patron = re.compile(re.escape(txt), re.I)
        # 1) Botones y enlaces
        for rol in ("button", "link", "tab", "menuitem", "radio", "option"):
            loc = page.get_by_role(rol, name=patron)
            if loc.count() > 0 and loc.first.is_visible():
                loc.first.click()
                return True
        # 2) Listas desplegables <select>
        for sel in page.locator("select").all():
            for opt in sel.locator("option").all():
                if patron.search(opt.inner_text() or ""):
                    sel.select_option(label=opt.inner_text())
                    return True
        # 3) Cualquier elemento con ese texto
        loc = page.get_by_text(patron)
        if loc.count() > 0 and loc.first.is_visible():
            loc.first.click()
            return True
    return False


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="es-CO", viewport={"width": 1280, "height": 900})
        try:
            page.goto(URL, wait_until="networkidle", timeout=90_000)
        except Exception as e:
            print("No se pudo abrir la página:", e)
            if MANUAL:
                avisar("Citas DIAN: error", f"No se pudo abrir la página: {e}")
            return 1
        page.wait_for_timeout(4000)
        guardar(page, "00_inicio")

        fallo = None
        for i, opciones in enumerate(PASOS, start=1):
            if not clic_por_texto(page, opciones):
                fallo = opciones[0]
                print(f"Paso {i}: no encontré '{fallo}'")
                break
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(3000)
            guardar(page, f"{i:02d}_{opciones[0].replace(' ', '_')}")
            print(f"Paso {i}: OK ({opciones[0]})")

        texto = page.inner_text("body").lower()
        browser.close()

    if fallo:
        if MANUAL:
            avisar("Citas DIAN: ajustar script", f"No encontré el botón '{fallo}'. Revisa las capturas.")
        return 1

    if any(f in texto for f in SIN_CITAS):
        print("Sin citas disponibles por ahora.")
        if MANUAL:
            avisar("Citas DIAN: prueba OK", "El script funciona. Por ahora no hay citas.")
        return 0

    print("¡Posible cita disponible!")
    avisar("¡Posible cita DIAN disponible!", "Entra ya a agendar: Persona natural > Video atención.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
