#!/usr/bin/env python3
"""
entities.py – Gestionale Mezzi
================================
Trasformazione dati tra Smartsheet e UI per ogni entità:
  - parse_*()  → converti una riga SS in dict leggibile dall'UI
  - build_*()  → converti dati UI in celle SS pronte per POST/PUT

Ogni entità segue lo stesso schema:
  1. parse_<entità>_row(ss_row)     → dict UI
  2. build_<entità>_cells(ui_data)  → list[cell_dict] per Smartsheet

Separazione netta: questo modulo NON sa nulla di HTTP né di caching.
"""

import json
from config import (
    # MANUTENZIONI
    COLUMNS, MANUT_READ_ONLY, MANUT_DATE_COLS, MANUT_CONTACT_COLS,
    MANUT_ID_TO_NAME,
    # VEHICLES
    VEHICLES_COLS, VEHICLES_READ_ONLY, VEHICLES_DATE_COLS,
    # REVISIONI
    REVISIONI_COLS, REVISIONI_READ_ONLY, REVISIONI_DATE_COLS,
    REVISIONI_CONTACT_COLS, REVISIONI_ID_TO_NAME,
    # RIFORNIMENTI
    RIFORNIMENTI_COLS, RIFORNIMENTI_READ_ONLY, RIFORNIMENTI_DATE_COLS,
    RIFORNIMENTI_CONTACT_COLS, RIFORNIMENTI_ID_TO_NAME,
    # PERSONALE
    PERSONALE_COLS, PERSONALE_READ_ONLY, PERSONALE_DATE_COLS,
    PERSONALE_ID_TO_NAME, PERSONALE_EMAIL_COL, PERSONALE_NOME_COL,
    # FORNITORI
    FORNITORI_COLS, FORNITORI_READ_ONLY, FORNITORI_DATE_COLS,
    FORNITORI_ID_TO_NAME,
    # SERBATOI
    SERBATOI_COLS, SERBATOI_READ_ONLY, SERBATOI_DATE_COLS,
    SERBATOI_ID_TO_NAME,
    # RICARICHE SRB
    RICARICHE_SRB_COLS, RICARICHE_SRB_READ_ONLY, RICARICHE_SRB_DATE_COLS,
    RICARICHE_SRB_CONTACT_COLS, RICARICHE_SRB_ID_TO_NAME,
    # LETTURE SRB
    LETTURE_SRB_COLS, LETTURE_SRB_READ_ONLY, LETTURE_SRB_DATE_COLS,
    LETTURE_SRB_CONTACT_COLS, LETTURE_SRB_ID_TO_NAME,
    # CONTATORI
    CONTATORI_COLS, CONTATORI_READ_ONLY, CONTATORI_DATE_COLS,
    CONTATORI_ID_TO_NAME,
    # RICAMBI
    RICAMBI_COLS, RICAMBI_READ_ONLY, RICAMBI_CONTACT_COLS, RICAMBI_ID_TO_NAME,
    # SPOSTAMENTI
    SPOSTAMENTI_COLS, SPOSTAMENTI_READ_ONLY, SPOSTAMENTI_CONTACT_COLS,
    SPOSTAMENTI_DATE_COLS, SPOSTAMENTI_ID_TO_NAME,
    # SPECIFICHE TECNICHE
    SPEC_TECNICHE_COLS, SPEC_TECNICHE_READ_ONLY, SPEC_TECNICHE_ID_TO_NAME,
)


# ================================================================
# UTILITY GENERICA
# ================================================================

def _cell_value(cell: dict, is_date: bool = False):
    """Estrae il valore più leggibile da una cella Smartsheet."""
    val = cell.get("value")
    if val is None:
        return None
    if is_date:
        return str(val)
    display = cell.get("displayValue")
    return display if display is not None else val


def _build_cell(col_id: int, value,
                is_contact: bool = False,
                is_numeric_coerce: bool = False) -> dict | None:
    """
    Costruisce un dict cella per Smartsheet.
    Ritorna None se la cella deve essere skippata (es. contatto vuoto).
    """
    cell = {"columnId": col_id}

    if is_contact:
        email = str(value).strip() if value else ""
        if not email:
            return None  # non azzerare mai un contatto esistente
        cell["objectValue"] = {"objectType": "CONTACT", "email": email}
        return cell

    if isinstance(value, bool):
        cell["value"] = value
    elif value == "" or value is None:
        cell["value"] = None
    elif isinstance(value, (int, float)):
        cell["value"] = value
    elif is_numeric_coerce:
        try:
            cell["value"] = (float(value) if "." in str(value)
                             else int(value))
        except (ValueError, TypeError):
            cell["value"] = str(value)
    else:
        cell["value"] = str(value)

    return cell


def translate_ss_error(err: dict, id_to_name: dict) -> dict:
    """Sostituisce gli ID colonna nei messaggi di errore SS con nomi leggibili."""
    msg = json.dumps(err)
    for col_id, col_name in id_to_name.items():
        msg = msg.replace(str(col_id), col_name)
    return json.loads(msg)


# ================================================================
# MANUTENZIONI
# ================================================================

def parse_manutenzione_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = MANUT_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = _cell_value(cell, is_date=(col_name in MANUT_DATE_COLS))
        if val is None:
            continue
        result[col_name] = val
    return result


def build_manutenzione_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in COLUMNS.items():
        if col_name in MANUT_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name],
                           is_contact=(col_name in MANUT_CONTACT_COLS))
        if cell is not None:
            cells.append(cell)
    return cells


def translate_manut_error(err: dict) -> dict:
    return translate_ss_error(err, MANUT_ID_TO_NAME)


# ================================================================
# VEHICLES
# ================================================================

# Cache dinamica colonne: {title: id}  (aggiornata da server.py alla GET)
_vehicles_dynamic_cols: dict | None = None


def get_vehicles_dynamic_cols() -> dict | None:
    return _vehicles_dynamic_cols


def set_vehicles_dynamic_cols(cols: dict) -> None:
    global _vehicles_dynamic_cols
    _vehicles_dynamic_cols = cols


def parse_vehicle_row_dynamic(row: dict, col_id_to_name: dict) -> dict:
    """Parsa una riga veicolo usando la mappa colonne dinamica (nome ← id)."""
    v = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = col_id_to_name.get(cell.get("columnId"))
        if not col_name:
            continue
        is_date = ("DATA" in col_name.upper() or "DATE" in col_name.upper())
        val = _cell_value(cell, is_date=is_date)
        if val is None:
            continue
        v[col_name] = val
    return v


def build_vehicle_cells(data: dict) -> list:
    """
    Costruisce le celle veicolo usando la mappa dinamica.
    Richiede che set_vehicles_dynamic_cols() sia già stato chiamato.
    """
    cols_map = _vehicles_dynamic_cols or VEHICLES_COLS
    cells = []
    for col_name, value in data.items():
        if col_name.startswith("_") or col_name in VEHICLES_READ_ONLY:
            continue
        col_id = cols_map.get(col_name)
        if not col_id:
            continue
        cell = _build_cell(col_id, value)
        if cell is not None:
            cells.append(cell)
    return cells


# ================================================================
# REVISIONI / DOCUMENTI
# ================================================================

def parse_revisione_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = REVISIONI_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = _cell_value(cell, is_date=(col_name in REVISIONI_DATE_COLS))
        if val is None:
            continue
        result[col_name] = val
    return result


def build_revisione_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in REVISIONI_COLS.items():
        if col_name in REVISIONI_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name],
                           is_contact=(col_name in REVISIONI_CONTACT_COLS))
        if cell is not None:
            cells.append(cell)
    return cells


def translate_revisione_error(err: dict) -> dict:
    return translate_ss_error(err, REVISIONI_ID_TO_NAME)


# ================================================================
# RIFORNIMENTI
# ================================================================

def parse_rifornimento_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = RIFORNIMENTI_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = _cell_value(cell, is_date=(col_name in RIFORNIMENTI_DATE_COLS))
        if val is None:
            continue
        result[col_name] = val
    return result


def build_rifornimento_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in RIFORNIMENTI_COLS.items():
        if col_name in RIFORNIMENTI_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name],
                           is_contact=(col_name in RIFORNIMENTI_CONTACT_COLS))
        if cell is not None:
            cells.append(cell)
    return cells


def translate_rifornimento_error(err: dict) -> dict:
    return translate_ss_error(err, RIFORNIMENTI_ID_TO_NAME)


# ================================================================
# PERSONALE
# ================================================================

def parse_personale_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = PERSONALE_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = cell.get("value")
        if col_name in PERSONALE_DATE_COLS:
            result[col_name] = str(val) if val is not None else None
            continue
        if val is None:
            continue
        display = cell.get("displayValue")
        result[col_name] = display if display is not None else val
    return result


def find_personale_by_email(rows: list, email: str) -> dict | None:
    """
    Cerca un dipendente per email (case-insensitive).
    `rows` è la lista grezza di righe SS (NON parsate).
    Ritorna {nome, email} oppure None.
    """
    email_lower = email.strip().lower()
    for row in rows:
        row_email = ""
        row_nome  = ""
        for cell in row.get("cells", []):
            cid = cell.get("columnId")
            val = cell.get("value") or cell.get("displayValue") or ""
            if cid == PERSONALE_EMAIL_COL:
                row_email = str(val).strip().lower()
            elif cid == PERSONALE_NOME_COL:
                row_nome = str(val).strip()
        if row_email == email_lower:
            return {"nome": row_nome, "email": row_email}
    return None


def build_personale_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in PERSONALE_COLS.items():
        if col_name in PERSONALE_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name])
        if cell is not None:
            cells.append(cell)
    return cells


# ================================================================
# FORNITORI
# ================================================================

def parse_fornitore_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = FORNITORI_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = cell.get("value")
        if col_name in FORNITORI_DATE_COLS:
            result[col_name] = str(val) if val is not None else None
            continue
        if val is None:
            continue
        display = cell.get("displayValue")
        result[col_name] = display if display is not None else val
    return result


def build_fornitore_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in FORNITORI_COLS.items():
        if col_name in FORNITORI_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name])
        if cell is not None:
            cells.append(cell)
    return cells


# ================================================================
# SERBATOI
# ================================================================

def parse_serbatoio_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = SERBATOI_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = cell.get("value")
        if col_name in SERBATOI_DATE_COLS:
            result[col_name] = str(val) if val is not None else None
            continue
        if val is None:
            continue
        display = cell.get("displayValue")
        result[col_name] = display if display is not None else val
    return result


def build_serbatoio_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in SERBATOI_COLS.items():
        if col_name in SERBATOI_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name],
                           is_numeric_coerce=True)
        if cell is not None:
            cells.append(cell)
    return cells


# ================================================================
# RICARICHE SERBATOI
# ================================================================

def parse_ricarica_srb_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = RICARICHE_SRB_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = cell.get("value")
        if col_name in RICARICHE_SRB_DATE_COLS:
            result[col_name] = str(val) if val is not None else None
            continue
        if val is None:
            continue
        display = cell.get("displayValue")
        result[col_name] = display if display is not None else val
    return result


def build_ricarica_srb_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in RICARICHE_SRB_COLS.items():
        if col_name in RICARICHE_SRB_READ_ONLY or col_name not in data:
            continue
        value = data[col_name]
        if col_name in RICARICHE_SRB_CONTACT_COLS:
            # CONTACT_LIST: imposta sia value sia objectValue
            if value:
                cells.append({
                    "columnId":    col_id,
                    "value":       str(value),
                    "objectValue": {"objectType": "CONTACT",
                                    "email": str(value)},
                })
            else:
                cells.append({"columnId": col_id, "value": None})
        else:
            cell = _build_cell(col_id, value, is_numeric_coerce=True)
            if cell is not None:
                cells.append(cell)
    return cells


# ================================================================
# LETTURE SERBATOI
# ================================================================

def parse_lettura_srb_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = LETTURE_SRB_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = cell.get("value")
        if col_name in LETTURE_SRB_DATE_COLS:
            result[col_name] = str(val) if val is not None else None
            continue
        if val is None:
            continue
        display = cell.get("displayValue")
        result[col_name] = display if display is not None else val
    return result


def build_lettura_srb_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in LETTURE_SRB_COLS.items():
        if col_name in LETTURE_SRB_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name],
                           is_contact=(col_name in LETTURE_SRB_CONTACT_COLS),
                           is_numeric_coerce=True)
        if cell is not None:
            cells.append(cell)
    return cells


# ================================================================
# CONTATORI
# ================================================================

def parse_contatore_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = CONTATORI_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = _cell_value(cell, is_date=(col_name in CONTATORI_DATE_COLS))
        if val is None:
            continue
        result[col_name] = val
    return result


def build_contatore_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in CONTATORI_COLS.items():
        if col_name in CONTATORI_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name])
        if cell is not None:
            cells.append(cell)
    return cells


# ================================================================
# RICAMBI / PARTI
# ================================================================

def parse_ricambio_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = RICAMBI_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = cell.get("value")
        if val is None:
            continue
        display = cell.get("displayValue")
        # Per i campi CONTACT_LIST usa displayValue (nome) se disponibile
        if col_name in RICAMBI_CONTACT_COLS:
            result[col_name] = display if display else val
        else:
            result[col_name] = display if display is not None else val
    return result


def build_ricambio_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in RICAMBI_COLS.items():
        if col_name in RICAMBI_READ_ONLY or col_name not in data:
            continue
        if col_name in RICAMBI_CONTACT_COLS:
            cell = _build_cell(col_id, data[col_name], is_contact=True)
        else:
            cell = _build_cell(col_id, data[col_name])
        if cell is not None:
            cells.append(cell)
    # Imposta Titolo = Nome Parte (colonna primary nascosta, obbligatoria)
    nome = data.get("Nome Parte", "").strip()
    if nome:
        titolo_id = RICAMBI_COLS["Titolo"]
        cells = [c for c in cells if c.get("columnId") != titolo_id]
        cells.append({"columnId": titolo_id, "value": nome})
    return cells


# ================================================================
# SPOSTAMENTI
# ================================================================

def parse_spostamento_row(row: dict) -> dict:
    result = {"_row_id": row["id"]}
    for cell in row.get("cells", []):
        col_name = SPOSTAMENTI_ID_TO_NAME.get(cell.get("columnId"))
        if not col_name:
            continue
        val = cell.get("value")
        if val is None:
            continue
        display = cell.get("displayValue")
        if col_name in SPOSTAMENTI_CONTACT_COLS:
            result[col_name] = display if display else val
        elif col_name in SPOSTAMENTI_DATE_COLS:
            result[col_name] = _cell_value(cell, is_date=True)
        else:
            result[col_name] = display if display is not None else val
    return result


def build_spostamento_cells(data: dict) -> list:
    cells = []
    for col_name, col_id in SPOSTAMENTI_COLS.items():
        if col_name in SPOSTAMENTI_READ_ONLY or col_name not in data:
            continue
        if col_name in SPOSTAMENTI_CONTACT_COLS:
            cell = _build_cell(col_id, data[col_name], is_contact=True)
        elif col_name in SPOSTAMENTI_DATE_COLS:
            cell = _build_cell(col_id, data[col_name])
        else:
            cell = _build_cell(col_id, data[col_name])
        if cell is not None:
            cells.append(cell)
    # Titolo = colonna primary nascosta: "ID Mezzo – Data Partenza"
    id_mezzo     = data.get("ID Mezzo", "").strip()
    data_part    = data.get("Data Partenza", "").strip()
    titolo_val   = f"{id_mezzo} – {data_part}" if id_mezzo else id_mezzo
    if titolo_val:
        titolo_id = SPOSTAMENTI_COLS["Titolo"]
        cells = [c for c in cells if c.get("columnId") != titolo_id]
        cells.append({"columnId": titolo_id, "value": titolo_val})
    return cells


# ================================================================
# SPECIFICHE TECNICHE
# ================================================================

def parse_spec_tecnica_row(row: dict) -> dict:
    """Converte una riga Smartsheet in dict leggibile dall'UI."""
    result = {"_row_id": row.get("id")}
    for cell in row.get("cells", []):
        col_id  = cell.get("columnId")
        col_name = SPEC_TECNICHE_ID_TO_NAME.get(col_id)
        if not col_name:
            continue
        result[col_name] = _cell_value(cell)
    return result


def build_spec_tecnica_cells(data: dict) -> list:
    """Converte dati UI in celle Smartsheet pronte per POST/PUT."""
    cells = []
    for col_name, col_id in SPEC_TECNICHE_COLS.items():
        if col_name in SPEC_TECNICHE_READ_ONLY or col_name not in data:
            continue
        cell = _build_cell(col_id, data[col_name])
        if cell is not None:
            cells.append(cell)
    # Colonna principale (hidden primary) = "ID Mezzo – Nome Specifica"
    id_mezzo  = data.get("ID Mezzo", "").strip()
    nome_spec = data.get("Nome Specifica", "").strip()
    titolo_val = f"{id_mezzo} – {nome_spec}" if id_mezzo else nome_spec
    if titolo_val:
        primary_id = SPEC_TECNICHE_COLS["Colonna principale"]
        cells = [c for c in cells if c.get("columnId") != primary_id]
        cells.append({"columnId": primary_id, "value": titolo_val})
    return cells
