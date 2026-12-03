"""Crea tests/fixtures/oggetti.xlsx, il file Excel di prova dell'ingresso (docs/catena.md, §3).

    python tests/fixtures/crea_oggetti_xlsx.py

openpyxl scrive le formule senza il valore calcolato, che invece Excel salva sempre: dopo il
salvataggio il valore si aggiunge a mano nel foglio, come farebbe Excel.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from openpyxl import Workbook

OUT = Path(__file__).parent / "oggetti.xlsx"
BASE = "https://www.esempio.it"

# Valori calcolati delle formule: (foglio n., cella) -> valore
CACHED = {
    (2, "B10"): "Glossario",
    (2, "C10"): "Glossari",
}


def build(path: Path) -> None:
    book = Workbook()

    # Foglio di servizio, messo per primo: non va mai letto come dati.
    service = book.active
    service.title = "template_verificati"
    service.append(["URL", "Categoria"])
    service.append([f"{BASE}/servizio.html", "Servizio"])

    arte = book.create_sheet("SS1 Arte")
    arte["A1"] = "Mappatura oggetti multimediali - SS1 Arte"
    arte.merge_cells("A1:D1")
    arte.append(["Titolo", "Link", "Tipo oggetto", "Note"])  # intestazione nella seconda riga
    arte.append(["Linea del tempo", "Apri", "Linee del tempo"])  # 3: collegamento con testo diverso
    arte["B3"].hyperlink = f"{BASE}/oggetti/linea.html"
    arte.append([])  # 4: vuota
    arte.append(["Galleria", f"  {BASE}/oggetti/galleria.html  ", "Gallerie", "da rifare"])  # 5: spazi
    arte.append(["Carta muta", None, "Carte"])  # 6: senza URL
    arte.append(["Linea del tempo (copia)", f"{BASE}/oggetti/linea.html", "Linee del tempo"])  # 7: ripetuto
    arte.append(["Intervista", f"{BASE}/media/intervista.mp4", "Video"])  # 8: file non HTML
    arte.append(["Senza schema", "www.esempio.it/oggetti/senza-schema.html", "Schede"])  # 9: non http(s)
    arte.append([  # 10: formule
        "Glossario",
        f'=HYPERLINK("{BASE}/oggetti/glossario.html","Glossario")',
        '=CONCATENATE("Gloss","ari")',
    ])
    arte.append(["Nascosta", f"{BASE}/oggetti/nascosta.html", "Schede"])  # 11: riga nascosta
    arte.row_dimensions[11].hidden = True
    arte.append(["Sezione 2"])  # 12: senza URL né categoria
    arte.append(["Galleria, seconda foto", f"{BASE}/oggetti/galleria.html?foto=2", "Gallerie"])  # 13

    storia = book.create_sheet("SS2 Storia")
    storia.append(["URL", "Categoria"])
    storia.append([f"{BASE}/storia/carta.html", "Carte"])

    altri = book.create_sheet("Altri nomi")
    altri.append(["Indirizzo web", "Genere"])
    altri.append([f"{BASE}/altri/mappa.html", "Mappe"])

    book.save(path)


def add_cached_values(path: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "copia.xlsx"
        shutil.copy(path, copy)
        with zipfile.ZipFile(copy) as src, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in src.infolist():
                data = src.read(item.filename)
                match = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", item.filename)
                if match:
                    text = data.decode("utf-8")
                    for (sheet, ref), value in CACHED.items():
                        if sheet == int(match.group(1)):
                            text = re.sub(
                                rf'<c r="{ref}"([^>]*)><f>(.*?)</f><v\s*/?>(?:</v>)?</c>',
                                rf'<c r="{ref}"\1 t="str"><f>\2</f><v>{value}</v></c>',
                                text,
                            )
                    data = text.encode("utf-8")
                dst.writestr(item, data)


if __name__ == "__main__":
    build(OUT)
    add_cached_values(OUT)
    print(f"Creato {OUT}")
