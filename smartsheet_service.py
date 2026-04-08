#!/usr/bin/env python3
"""
smartsheet_service.py – Gestionale Mezzi
=========================================
Layer di accesso a Smartsheet:
  - ss_request()         → chiamata HTTP autenticata a Smartsheet API
  - SmartsheetCache      → cache in-memory TTL per le GET (riduce chiamate API)
  - fetch_sheet()        → legge un foglio intero, con cache opzionale
  - fetch_row()          → legge una singola riga
  - attach_file_to_row() → allega un file (multipart) a una riga

Tutto il resto del codice deve usare queste funzioni anziché chiamare
Smartsheet direttamente.
"""

import json
import time
import base64
import urllib.request
import urllib.error

from config import SMARTSHEET_TOKEN, SMARTSHEET_BASE, CACHE_TTL_SECONDS


# ================================================================
# CACHE IN-MEMORY (TTL)
# ================================================================

class SmartsheetCache:
    """
    Cache in-memory con scadenza TTL.

    Uso:
        cache.get(key)         → valore o None se scaduto/mancante
        cache.set(key, value)  → salva con timestamp
        cache.invalidate(key)  → rimuove una chiave (dopo una scrittura)
        cache.invalidate_all() → svuota tutta la cache
    """

    def __init__(self, ttl: int = CACHE_TTL_SECONDS):
        self._store: dict = {}
        self._ttl   = ttl

    def get(self, key: str):
        if self._ttl <= 0:
            return None
        entry = self._store.get(key)
        if entry is None:
            return None
        value, ts = entry
        if time.time() - ts > self._ttl:
            del self._store[key]
            return None
        return value

    def set(self, key: str, value) -> None:
        if self._ttl > 0:
            self._store[key] = (value, time.time())

    def invalidate(self, key: str) -> None:
        self._store.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> None:
        """Rimuove tutte le chiavi che iniziano con `prefix`."""
        keys = [k for k in self._store if k.startswith(prefix)]
        for k in keys:
            del self._store[k]

    def invalidate_all(self) -> None:
        self._store.clear()

    def stats(self) -> dict:
        return {"entries": len(self._store), "ttl_seconds": self._ttl}


# Istanza globale della cache – importata dagli altri moduli
cache = SmartsheetCache()


# ================================================================
# CLIENT HTTP SMARTSHEET
# ================================================================

def ss_request(method: str, path: str, body=None,
               raw_body=None, raw_content_type=None):
    """
    Esegue una chiamata HTTP a Smartsheet API.

    Parametri:
        method            – GET, POST, PUT, DELETE
        path              – es. "/sheets/123456/rows"
        body              – dict Python (serializzato come JSON)
        raw_body          – bytes (per multipart upload)
        raw_content_type  – Content-Type da usare con raw_body

    Ritorna:
        (response_dict, http_status_code)
    """
    url = SMARTSHEET_BASE + path

    if raw_body is not None:
        data         = raw_body
        content_type = raw_content_type or "application/octet-stream"
    else:
        data         = (json.dumps(body, ensure_ascii=False).encode("utf-8")
                        if body is not None else None)
        content_type = "application/json"

    headers = {
        "Authorization": "Bearer " + SMARTSHEET_TOKEN,
        "Content-Type":  content_type,
    }
    if data is not None:
        headers["Content-Length"] = str(len(data))

    req = urllib.request.Request(url, data=data,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8")), resp.status
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8")), e.code
        except Exception:
            return {"message": str(e)}, e.code
    except Exception as e:
        return {"message": str(e)}, 500


# ================================================================
# HELPERS DI ALTO LIVELLO
# ================================================================

def fetch_sheet(sheet_id: int, page_size: int = 500,
                use_cache: bool = True) -> tuple:
    """
    Legge un foglio Smartsheet completo.

    Usa la cache se `use_cache=True` e CACHE_TTL_SECONDS > 0.
    Ritorna (result_dict, http_status).
    """
    key = f"sheet:{sheet_id}:{page_size}"
    if use_cache:
        cached = cache.get(key)
        if cached is not None:
            return cached, 200

    result, status = ss_request(
        "GET", f"/sheets/{sheet_id}?pageSize={page_size}"
    )
    if status == 200 and use_cache:
        cache.set(key, result)
    return result, status


def fetch_row(sheet_id: int, row_id: int) -> tuple:
    """
    Legge una singola riga da Smartsheet (non cached – si usa dopo write).
    Ritorna (row_dict, http_status).
    """
    return ss_request("GET", f"/sheets/{sheet_id}/rows/{row_id}")


def invalidate_sheet_cache(sheet_id: int) -> None:
    """
    Invalida la cache di un foglio dopo una scrittura.
    Da chiamare dopo ogni POST / PUT su quel foglio.
    """
    cache.invalidate_prefix(f"sheet:{sheet_id}:")


# ================================================================
# ALLEGATI (multipart upload)
# ================================================================

def attach_file_to_row(sheet_id: int, row_id: int,
                       filename: str, content_type: str,
                       b64_data: str) -> tuple:
    """
    Allega un file (codificato base64) a una riga Smartsheet.

    Parametri:
        sheet_id     – ID del foglio
        row_id       – ID della riga
        filename     – nome del file
        content_type – MIME type (es. "application/pdf")
        b64_data     – file codificato in base64

    Ritorna:
        (result_dict, http_status)
    """
    try:
        file_bytes = base64.b64decode(b64_data)
    except Exception:
        return {"error": "Dati file non validi (base64 malformato)"}, 400

    boundary = "----SmartsheetBoundaryXYZ123abc"
    header   = (
        "--" + boundary + "\r\n"
        "Content-Disposition: form-data; name=\"file\"; "
        "filename=\"" + filename + "\"\r\n"
        "Content-Type: " + content_type + "\r\n\r\n"
    ).encode("utf-8")
    footer = ("\r\n--" + boundary + "--\r\n").encode("utf-8")
    body   = header + file_bytes + footer

    url = (SMARTSHEET_BASE + "/sheets/" + str(sheet_id) +
           "/rows/" + str(row_id) + "/attachments")
    ct  = "multipart/form-data; boundary=" + boundary

    headers = {
        "Authorization":  "Bearer " + SMARTSHEET_TOKEN,
        "Content-Type":   ct,
        "Content-Length": str(len(body)),
    }
    req = urllib.request.Request(url, data=body,
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            return {"ok": True, "id": res.get("result", {}).get("id")}, 200
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8")), e.code
        except Exception:
            return {"message": str(e)}, e.code
    except Exception as e:
        return {"message": str(e)}, 500
