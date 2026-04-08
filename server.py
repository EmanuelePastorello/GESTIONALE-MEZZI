#!/usr/bin/env python3
"""
server.py – Gestionale Mezzi (router principale)
==================================================
Avvia con:  python server.py
Poi apri:   http://localhost:3001   (o l'IP LAN per accesso da telefono)

Moduli:
  config.py              → costanti, IDs, mappature colonne
  smartsheet_service.py  → client HTTP Smartsheet + cache TTL
  entities.py            → parse / build per ogni entità
  auth.py                → autenticazione, token, RBAC
  users.py               → SQLite utenti + sessioni
  webauthn_service.py    → biometria WebAuthn
"""
from __future__ import annotations

import json
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# ── moduli interni ──────────────────────────────────────────────
from config import (
    PORT, HTML_FILE, ALLOWED_ORIGIN,
    MANUTENZIONI_SHEET_ID, VEHICLES_SHEET_ID, REVISIONI_SHEET_ID,
    RIFORNIMENTI_SHEET_ID, PERSONALE_SHEET_ID, FORNITORI_SHEET_ID,
    SERBATOI_SHEET_ID, RICARICHE_SRB_SHEET_ID, LETTURE_SRB_SHEET_ID,
    CONTATORI_SHEET_ID, RICAMBI_SHEET_ID, SPOSTAMENTI_SHEET_ID,
    SPEC_TECNICHE_SHEET_ID,
    COLUMNS, REVISIONI_COLS,
)
from smartsheet_service import (
    ss_request, fetch_sheet, fetch_row,
    attach_file_to_row, invalidate_sheet_cache,
)
from entities import (
    parse_manutenzione_row, build_manutenzione_cells, translate_manut_error,
    parse_vehicle_row_dynamic, build_vehicle_cells, set_vehicles_dynamic_cols,
    parse_revisione_row, build_revisione_cells, translate_revisione_error,
    parse_rifornimento_row, build_rifornimento_cells, translate_rifornimento_error,
    parse_personale_row, build_personale_cells, find_personale_by_email,
    parse_fornitore_row, build_fornitore_cells,
    parse_serbatoio_row, build_serbatoio_cells,
    parse_ricarica_srb_row, build_ricarica_srb_cells,
    parse_lettura_srb_row, build_lettura_srb_cells,
    parse_contatore_row, build_contatore_cells,
    parse_ricambio_row, build_ricambio_cells,
    parse_spostamento_row, build_spostamento_cells,
    parse_spec_tecnica_row, build_spec_tecnica_cells,
)
from auth import check_auth, require_role, can_write_resource
from users import (
    init_db, get_user_by_email, verify_password,
    create_session, revoke_session,
    create_user, list_users, update_user,
    get_webauthn_credentials_for_user,
    get_user_permissions, set_user_permissions, get_all_permissions,
    ALL_SCREENS, SCREEN_LABELS,
    ROLE_ADMIN, ROLE_OPERATORE, SESSION_DAYS,
)
import webauthn_service as wa
from datetime import datetime, timedelta, timezone

# ── Inizializza DB utenti all'avvio ─────────────────────────────
init_db()


# ================================================================
# HTTP HANDLER
# ================================================================

class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        pass  # silenzia i log di default

    # ── CORS ──────────────────────────────────────────────────────

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin",  ALLOWED_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    # ── HELPERS ───────────────────────────────────────────────────

    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def _row_id(self, s: str) -> int | None:
        try:
            return int(s)
        except ValueError:
            return None

    def _rp_id(self) -> str:
        """Ricava l'RP ID WebAuthn dall'header Host (es. '192.168.1.5')."""
        host = self.headers.get("Host", "localhost")
        return host.split(":")[0]   # rimuove la porta

    # ── AUTH GUARD ────────────────────────────────────────────────

    def _require_auth(self) -> dict | None:
        """
        Controlla l'Authorization header. Se valido ritorna il dict utente.
        Se non valido invia 401 e ritorna None.
        """
        user = check_auth(dict(self.headers))
        if not user:
            self._send_json({"error": "Non autenticato", "code": "UNAUTHORIZED"}, 401)
        return user

    def _require_admin(self) -> dict | None:
        """Richiede auth + ruolo admin. Ritorna dict utente o None."""
        user = self._require_auth()
        if not user:
            return None
        if not require_role(user, ROLE_ADMIN):
            self._send_json({"error": "Richiesto ruolo admin", "code": "FORBIDDEN"}, 403)
            return None
        return user

    # ── GET ───────────────────────────────────────────────────────

    def do_GET(self):
        path = urlparse(self.path).path

        # Serve l'HTML (no-cache)
        if path in ("/", "/index.html"):
            try:
                with open(HTML_FILE, "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("Pragma",  "no-cache")
                self.send_header("Expires", "0")
                self._cors()
                self.end_headers()
                self.wfile.write(content)
            except FileNotFoundError:
                self._send_json({"error": HTML_FILE + " non trovato"}, 404)
            return

        # ── Endpoint pubblici (no auth) ───────────────────────────
        if path == "/api/auth/me":
            self._auth_me(); return

        # ── Endpoint protetti ─────────────────────────────────────
        user = self._require_auth()
        if not user:
            return

        routes = {
            "/api/manutenzioni":    self._get_manutenzioni,
            "/api/vehicles":        self._get_vehicles,
            "/api/revisioni":       self._get_revisioni,
            "/api/rifornimenti":    self._get_rifornimenti,
            "/api/personale":       self._get_personale,
            "/api/personale/all":   self._get_personale_all,
            "/api/contatori":       self._get_contatori,
            "/api/fornitori":       self._get_fornitori,
            "/api/serbatoi":        self._get_serbatoi,
            "/api/letture":         self._get_letture_srb,
            "/api/admin/users":        lambda: self._admin_list_users(user),
            "/api/admin/permissions":  lambda: self._admin_get_permissions(user),
            "/api/admin/cache/invalidate": lambda: self._admin_cache_invalidate(user),
            "/api/permissions/me":     lambda: self._get_my_permissions(user),
            "/api/webauthn/credentials": lambda: self._wa_list_credentials(user),
            "/api/ricambi":             self._get_ricambi,
            "/api/spostamenti":         self._get_spostamenti,
            "/api/spec-tecniche":       self._get_spec_tecniche,
        }
        handler = routes.get(path)
        if handler:
            handler()
        else:
            self._send_json({"error": "Not found"}, 404)

    # ── POST ──────────────────────────────────────────────────────

    def do_POST(self):
        path  = urlparse(self.path).path
        parts = [p for p in path.split("/") if p]

        # ── Endpoint pubblici (no auth required) ─────────────────
        if parts == ["api", "auth", "login"]:
            self._auth_login(); return
        if parts == ["api", "webauthn", "auth-challenge"]:
            self._wa_auth_challenge(); return
        if parts == ["api", "webauthn", "auth-complete"]:
            self._wa_auth_complete(); return

        # ── Tutti gli altri endpoint richiedono auth ───────────────
        user = self._require_auth()
        if not user:
            return

        # POST /api/auth/logout
        if parts == ["api", "auth", "logout"]:
            self._auth_logout(); return

        # POST /api/admin/users  (admin only)
        if parts == ["api", "admin", "users"]:
            self._admin_create_user(user); return

        # POST /api/webauthn/register-challenge
        if parts == ["api", "webauthn", "register-challenge"]:
            self._wa_register_challenge(user); return

        # POST /api/webauthn/register-complete
        if parts == ["api", "webauthn", "register-complete"]:
            self._wa_register_complete(user); return

        # DELETE credential  POST /api/webauthn/credentials/<credId>/delete
        if (len(parts) == 5 and parts[:2] == ["api", "webauthn"]
                and parts[4] == "delete"):
            self._wa_delete_credential(user, parts[3]); return

        # POST /api/<resource>
        if len(parts) == 2:
            resource = parts[1]
            if not can_write_resource(user, resource):
                self._send_json({"error": "Permessi insufficienti", "code": "FORBIDDEN"}, 403)
                return
            create_map = {
                "manutenzioni": self._create_manutenzione,
                "vehicles":     self._create_vehicle,
                "revisioni":    self._create_revisione,
                "rifornimenti": self._create_rifornimento,
                "personale":    self._create_personale,
                "contatori":    self._create_contatore,
                "fornitori":    self._create_fornitore,
                "serbatoi":     self._create_serbatoio,
                "ricariche":    self._create_ricarica_srb,
                "letture":      self._create_lettura_srb,
                "ricambi":      self._create_ricambio,
                "spostamenti":  self._create_spostamento,
                "spec-tecniche": self._create_spec_tecnica,
            }
            handler = create_map.get(resource)
            if handler:
                handler(); return

        # POST /api/<resource>/<rowId>/attach
        if len(parts) == 4 and parts[0] == "api" and parts[3] == "attach":
            resource = parts[1]
            row_id   = self._row_id(parts[2])
            if row_id is None:
                self._send_json({"error": "row_id non valido"}, 400); return
            sheet_map = {
                "manutenzioni": MANUTENZIONI_SHEET_ID,
                "vehicles":     VEHICLES_SHEET_ID,
                "revisioni":    REVISIONI_SHEET_ID,
                "rifornimenti": RIFORNIMENTI_SHEET_ID,
                "personale":    PERSONALE_SHEET_ID,
                "contatori":    CONTATORI_SHEET_ID,
                "fornitori":    FORNITORI_SHEET_ID,
                "serbatoi":     SERBATOI_SHEET_ID,
                "ricariche":    RICARICHE_SRB_SHEET_ID,
                "letture":      LETTURE_SRB_SHEET_ID,
                "ricambi":      RICAMBI_SHEET_ID,
                "spostamenti":  SPOSTAMENTI_SHEET_ID,
                "spec-tecniche": SPEC_TECNICHE_SHEET_ID,
            }
            sheet_id = sheet_map.get(resource)
            if sheet_id:
                self._attach_file(row_id, sheet_id); return

        self._send_json({"error": "Not found"}, 404)

    # ── PUT ───────────────────────────────────────────────────────

    def do_PUT(self):
        path  = urlparse(self.path).path
        parts = [p for p in path.split("/") if p]

        user = self._require_auth()
        if not user:
            return

        # PUT /api/admin/permissions/<user_id>
        if (len(parts) == 4 and parts[0] == "api"
                and parts[1] == "admin" and parts[2] == "permissions"):
            self._admin_set_permissions(user, parts[3]); return

        if len(parts) == 3 and parts[0] == "api":
            resource = parts[1]
            row_id   = self._row_id(parts[2])
            if row_id is None:
                self._send_json({"error": "row_id non valido"}, 400); return

            # PUT /api/admin/users/<id>
            if resource == "admin":
                self._admin_update_user(user, parts[2]); return

            if not can_write_resource(user, resource):
                self._send_json({"error": "Permessi insufficienti", "code": "FORBIDDEN"}, 403)
                return

            update_map = {
                "manutenzioni": self._update_manutenzione,
                "vehicles":     self._update_vehicle,
                "revisioni":    self._update_revisione,
                "rifornimenti": self._update_rifornimento,
                "personale":    self._update_personale,
                "contatori":    self._update_contatore,
                "fornitori":    self._update_fornitore,
                "serbatoi":     self._update_serbatoio,
                "ricambi":      self._update_ricambio,
                "spostamenti":  self._update_spostamento,
                "spec-tecniche": self._update_spec_tecnica,
            }
            handler = update_map.get(resource)
            if handler:
                handler(row_id); return

        self._send_json({"error": "Not found"}, 404)


    # ================================================================
    # AUTH ENDPOINTS
    # ================================================================

    def _auth_login(self):
        """POST /api/auth/login  → {token, user, expires_at}"""
        data     = self._read_body()
        email    = data.get("email", "").strip().lower()
        password = data.get("password", "")
        device   = data.get("device", "")

        if not email or not password:
            self._send_json({"error": "Email e password obbligatorie"}, 400)
            return

        user = get_user_by_email(email)
        if not user or not user.get("attivo"):
            # timing-safe: esegui verify anche se utente non esiste
            verify_password("x:y", password)
            self._send_json({"error": "Credenziali non valide"}, 401)
            return

        if not verify_password(user["password_hash"], password):
            self._send_json({"error": "Credenziali non valide"}, 401)
            return

        token = create_session(user["id"], device or "Browser")
        expires_at = (datetime.now(timezone.utc) +
                      timedelta(days=SESSION_DAYS)).isoformat()
        self._send_json({
            "token":      token,
            "expires_at": expires_at,
            "user": {
                "id":    user["id"],
                "email": user["email"],
                "nome":  user["nome"],
                "ruolo": user["ruolo"],
            }
        })

    def _auth_me(self):
        """GET /api/auth/me  → verifica token e ritorna info utente."""
        user = check_auth(dict(self.headers))
        if not user:
            self._send_json({"error": "Non autenticato", "code": "UNAUTHORIZED"}, 401)
            return
        self._send_json({
            "id":    user["id"],
            "email": user["email"],
            "nome":  user["nome"],
            "ruolo": user["ruolo"],
        })

    def _auth_logout(self):
        """POST /api/auth/logout  → invalida il token corrente."""
        auth_header = self.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            revoke_session(auth_header[7:].strip())
        self._send_json({"ok": True})

    # ================================================================
    # ADMIN: GESTIONE UTENTI
    # ================================================================

    def _admin_list_users(self, user: dict):
        """GET /api/admin/users  (admin only)"""
        if not require_role(user, ROLE_ADMIN):
            self._send_json({"error": "Richiesto ruolo admin"}, 403); return
        self._send_json(list_users())

    def _admin_create_user(self, user: dict):
        """POST /api/admin/users  (admin only)"""
        if not require_role(user, ROLE_ADMIN):
            self._send_json({"error": "Richiesto ruolo admin"}, 403); return
        data = self._read_body()
        try:
            new_user = create_user(
                email    = data.get("email", ""),
                password = data.get("password", ""),
                nome     = data.get("nome", ""),
                ruolo    = data.get("ruolo", ROLE_OPERATORE),
            )
            self._send_json(new_user, 201)
        except ValueError as e:
            self._send_json({"error": str(e)}, 400)

    def _admin_update_user(self, user: dict, user_id_str: str):
        """PUT /api/admin/users/<id>  (admin only)"""
        if not require_role(user, ROLE_ADMIN):
            self._send_json({"error": "Richiesto ruolo admin"}, 403); return
        uid = self._row_id(user_id_str)
        if uid is None:
            self._send_json({"error": "ID utente non valido"}, 400); return
        data = self._read_body()
        try:
            updated = update_user(uid, **data)
            self._send_json(updated)
        except ValueError as e:
            self._send_json({"error": str(e)}, 400)

    # ================================================================
    # PERMESSI SCHERMATE
    # ================================================================

    def _get_my_permissions(self, user: dict):
        """GET /api/permissions/me  → {screen_id: bool} per l'utente loggato."""
        if user["ruolo"] == ROLE_ADMIN:
            # Gli admin vedono sempre tutto
            perms = {s: True for s in ALL_SCREENS}
        else:
            perms = get_user_permissions(user["id"])
        self._send_json({"permissions": perms, "screens": ALL_SCREENS,
                         "labels": SCREEN_LABELS})

    def _admin_get_permissions(self, user: dict):
        """GET /api/admin/permissions  → tutti i permessi di tutti gli utenti (admin only)."""
        if not require_role(user, ROLE_ADMIN):
            self._send_json({"error": "Richiesto ruolo admin"}, 403); return
        users = list_users()
        all_perms = get_all_permissions()
        # Arricchisce con nome/email
        result = []
        for u in users:
            uid = u["id"]
            result.append({
                "id":          uid,
                "email":       u["email"],
                "nome":        u["nome"],
                "ruolo":       u["ruolo"],
                "attivo":      u["attivo"],
                "permissions": all_perms.get(uid, {s: True for s in ALL_SCREENS}),
            })
        self._send_json({"users": result, "screens": ALL_SCREENS,
                         "labels": SCREEN_LABELS})

    def _admin_set_permissions(self, user: dict, user_id_str: str):
        """PUT /api/admin/permissions/<user_id>  → aggiorna permessi (admin only)."""
        if not require_role(user, ROLE_ADMIN):
            self._send_json({"error": "Richiesto ruolo admin"}, 403); return
        uid = self._row_id(user_id_str)
        if uid is None:
            self._send_json({"error": "ID utente non valido"}, 400); return
        data = self._read_body()
        permissions = data.get("permissions", {})
        if not isinstance(permissions, dict):
            self._send_json({"error": "permissions deve essere un oggetto {screen: bool}"}, 400); return
        set_user_permissions(uid, permissions)
        self._send_json({"ok": True, "user_id": uid,
                         "permissions": get_user_permissions(uid)})

    # ================================================================
    # RICAMBI / PARTI
    # ================================================================

    def _get_ricambi(self):
        """GET /api/ricambi → lista ricambi dal foglio Ricambi_Parti"""
        result, status = fetch_sheet(RICAMBI_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_ricambio_row(r) for r in result.get("rows", [])])

    def _create_ricambio(self):
        """POST /api/ricambi → nuovo ricambio"""
        data  = self._read_body()
        cells = build_ricambio_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{RICAMBI_SHEET_ID}/rows",
            [{"toBottom": True, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(RICAMBI_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(RICAMBI_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_ricambio_row(full), 201); return
            self._send_json({"message": "Ricambio creato"}, 201)
        else:
            self._send_json({"error": result}, status)

    def _update_ricambio(self, row_id: int):
        """PUT /api/ricambi/<rowId> → aggiorna ricambio"""
        data  = self._read_body()
        cells = build_ricambio_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{RICAMBI_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(RICAMBI_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(RICAMBI_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_ricambio_row(full)); return
            self._send_json({"message": "Ricambio aggiornato"})
        else:
            self._send_json({"error": result}, status)

    # ================================================================
    # SPOSTAMENTI
    # ================================================================

    def _get_spostamenti(self):
        """GET /api/spostamenti → lista spostamenti"""
        result, status = fetch_sheet(SPOSTAMENTI_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        rows = sorted(
            [parse_spostamento_row(r) for r in result.get("rows", [])],
            key=lambda r: r.get("Data Partenza", "") or "",
            reverse=True,
        )
        self._send_json(rows)

    def _create_spostamento(self):
        """POST /api/spostamenti → nuovo spostamento"""
        data  = self._read_body()
        cells = build_spostamento_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return
        result, status = ss_request("POST",
            f"/sheets/{SPOSTAMENTI_SHEET_ID}/rows",
            [{"toBottom": True, "cells": cells}])
        if status in (200, 201):
            invalidate_sheet_cache(SPOSTAMENTI_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(SPOSTAMENTI_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_spostamento_row(full), 201); return
            self._send_json({"message": "Spostamento creato"}, 201)
        else:
            self._send_json({"error": result}, status)

    def _update_spostamento(self, row_id: int):
        """PUT /api/spostamenti/<rowId> → aggiorna spostamento"""
        data  = self._read_body()
        cells = build_spostamento_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return
        result, status = ss_request("PUT",
            f"/sheets/{SPOSTAMENTI_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])
        if status == 200:
            invalidate_sheet_cache(SPOSTAMENTI_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(SPOSTAMENTI_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_spostamento_row(full)); return
            self._send_json({"message": "Spostamento aggiornato"})
        else:
            self._send_json({"error": result}, status)

    # ── SPECIFICHE TECNICHE ───────────────────────────────────────

    def _get_spec_tecniche(self):
        """GET /api/spec-tecniche?id_mezzo=<id> → specifiche del mezzo"""
        qs       = parse_qs(urlparse(self.path).query)
        id_mezzo = qs.get("id_mezzo", [None])[0]
        result, status = fetch_sheet(SPEC_TECNICHE_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        rows = [parse_spec_tecnica_row(r) for r in result.get("rows", [])]
        if id_mezzo:
            rows = [r for r in rows
                    if str(r.get("ID Mezzo", "")).lower() == id_mezzo.lower()]
        rows.sort(key=lambda r: (r.get("Categoria", "") or "", r.get("Nome Specifica", "") or ""))
        self._send_json(rows)

    def _create_spec_tecnica(self):
        """POST /api/spec-tecniche → nuova specifica tecnica"""
        data  = self._read_body()
        cells = build_spec_tecnica_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return
        result, status = ss_request("POST",
            f"/sheets/{SPEC_TECNICHE_SHEET_ID}/rows",
            [{"toBottom": True, "cells": cells}])
        if status in (200, 201):
            invalidate_sheet_cache(SPEC_TECNICHE_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(SPEC_TECNICHE_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_spec_tecnica_row(full), 201); return
            self._send_json({"message": "Specifica creata"}, 201)
        else:
            self._send_json({"error": result}, status)

    def _update_spec_tecnica(self, row_id: int):
        """PUT /api/spec-tecniche/<rowId> → aggiorna specifica tecnica"""
        data  = self._read_body()
        cells = build_spec_tecnica_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return
        result, status = ss_request("PUT",
            f"/sheets/{SPEC_TECNICHE_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])
        if status == 200:
            invalidate_sheet_cache(SPEC_TECNICHE_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(SPEC_TECNICHE_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_spec_tecnica_row(full)); return
            self._send_json({"message": "Specifica aggiornata"})
        else:
            self._send_json({"error": result}, status)

    def _admin_cache_invalidate(self, user: dict):
        """
        GET /api/admin/cache/invalidate  (admin only)
        Svuota immediatamente tutta la cache in-memory Smartsheet.
        Utile quando si sa che i dati su Smartsheet sono stati modificati
        fuori dall'app (es. manualmente o tramite automazioni).
        Risposta: {"ok": True, "message": "Cache svuotata"}
        """
        if not require_role(user, ROLE_ADMIN):
            self._send_json({"error": "Richiesto ruolo admin"}, 403); return
        from smartsheet_service import cache as _cache
        _cache.invalidate_all()
        self._send_json({"ok": True, "message": "Cache Smartsheet svuotata. Prossime letture da Smartsheet live."})

    # ================================================================
    # WEBAUTHN
    # ================================================================

    def _wa_register_challenge(self, user: dict):
        """POST /api/webauthn/register-challenge  (auth required)"""
        rp_id = self._rp_id()
        result = wa.create_registration_challenge(
            user_id          = user["id"],
            user_email       = user["email"],
            user_display_name= user["nome"],
            rp_id            = rp_id,
        )
        self._send_json(result)

    def _wa_register_complete(self, user: dict):
        """POST /api/webauthn/register-complete  (auth required)"""
        if not wa.is_available():
            self._send_json({"error": "WebAuthn non disponibile (cbor2 mancante)"}, 503)
            return
        data = self._read_body()
        try:
            wa.complete_registration(
                challenge_key         = data.get("challenge_key", ""),
                credential_id         = data.get("credential_id", ""),
                client_data_json_b64  = data.get("clientDataJSON", ""),
                attestation_object_b64= data.get("attestationObject", ""),
                device_label          = data.get("device_label", ""),
            )
            self._send_json({"ok": True})
        except (ValueError, Exception) as e:
            self._send_json({"error": str(e)}, 400)

    def _wa_auth_challenge(self):
        """POST /api/webauthn/auth-challenge  (pubblico)"""
        rp_id = self._rp_id()
        data  = self._read_body()
        # user_id_hint opzionale: se l'email è nel body, cerca il suo ID
        user_id_hint = None
        email_hint   = data.get("email", "").strip().lower()
        if email_hint:
            u = get_user_by_email(email_hint)
            if u:
                user_id_hint = u["id"]
        result = wa.create_auth_challenge(rp_id, user_id_hint)
        self._send_json(result)

    def _wa_auth_complete(self):
        """POST /api/webauthn/auth-complete  (pubblico)  → {token, user}"""
        if not wa.is_available():
            self._send_json({"error": "WebAuthn non disponibile"}, 503)
            return
        data = self._read_body()
        device = self.headers.get("User-Agent", "")[:80]
        try:
            result = wa.complete_authentication(
                challenge_b64          = data.get("challenge", ""),
                credential_id          = data.get("credential_id", ""),
                client_data_json_b64   = data.get("clientDataJSON", ""),
                authenticator_data_b64 = data.get("authenticatorData", ""),
                signature_b64          = data.get("signature", ""),
                device_name            = device,
            )
            self._send_json(result)
        except Exception as e:
            self._send_json({"error": str(e)}, 401)

    def _wa_list_credentials(self, user: dict):
        """GET /api/webauthn/credentials  → lista credenziali biometriche utente"""
        creds = get_webauthn_credentials_for_user(user["id"])
        self._send_json(creds)

    def _wa_delete_credential(self, user: dict, cred_id: str):
        """POST /api/webauthn/credentials/<credId>/delete"""
        from users import delete_webauthn_credential
        ok = delete_webauthn_credential(cred_id, user["id"])
        self._send_json({"ok": ok})

    # ================================================================
    # MANUTENZIONI
    # ================================================================

    def _get_manutenzioni(self):
        result, status = fetch_sheet(MANUTENZIONI_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_manutenzione_row(r)
                         for r in result.get("rows", [])])

    def _create_manutenzione(self):
        data  = self._read_body()
        cells = build_manutenzione_cells(data)

        titolo = data.get("Nome Asset", data.get("ID Mezzo", "Nuovo"))
        dp     = data.get("Data Apertura", "")
        if dp:
            titolo = titolo + " – " + dp
        cells.insert(0, {"columnId": COLUMNS["Titolo"], "value": titolo})

        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{MANUTENZIONI_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(MANUTENZIONI_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(MANUTENZIONI_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_manutenzione_row(full), 201)
                    return
            self._send_json({"message": "Riga creata", "_row_id": None}, 201)
        else:
            self._send_json({"error": translate_manut_error(result)}, status)

    def _update_manutenzione(self, row_id: int):
        data  = self._read_body()
        cells = build_manutenzione_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{MANUTENZIONI_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(MANUTENZIONI_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(MANUTENZIONI_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_manutenzione_row(full)); return
            self._send_json({"message": "Riga aggiornata"})
        else:
            self._send_json({"error": translate_manut_error(result)}, status)


    # ================================================================
    # VEHICLES
    # ================================================================

    def _get_vehicles(self):
        result, status = fetch_sheet(VEHICLES_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return

        col_id_to_name = {col["id"]: col["title"]
                          for col in result.get("columns", [])}
        # aggiorna la mappa dinamica per le scritture successive
        set_vehicles_dynamic_cols({v: k for k, v in col_id_to_name.items()})

        vehicles = [parse_vehicle_row_dynamic(r, col_id_to_name)
                    for r in result.get("rows", [])
                    if r.get("cells")]
        # filtra righe senza ID né nome
        vehicles = [v for v in vehicles
                    if v.get("ID Mezzo") or v.get("Nome Asset")]
        self._send_json(vehicles)

    def _create_vehicle(self):
        data  = self._read_body()
        cells = build_vehicle_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{VEHICLES_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(VEHICLES_SHEET_ID)
            created = result.get("result", [])
            if created:
                # Recupera colonne per parse dinamica
                sheet, fs = fetch_sheet(VEHICLES_SHEET_ID, use_cache=False)
                col_id_to_name = {}
                if fs == 200:
                    col_id_to_name = {col["id"]: col["title"]
                                      for col in sheet.get("columns", [])}
                full, fr = fetch_row(VEHICLES_SHEET_ID, created[0]["id"])
                if fr == 200:
                    self._send_json(
                        parse_vehicle_row_dynamic(full, col_id_to_name), 201)
                    return
            self._send_json({"message": "Mezzo creato", "_row_id": None}, 201)
        else:
            self._send_json({"error": result}, status)

    def _update_vehicle(self, row_id: int):
        data  = self._read_body()
        cells = build_vehicle_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{VEHICLES_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(VEHICLES_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                sheet, fs = fetch_sheet(VEHICLES_SHEET_ID, use_cache=False)
                col_id_to_name = {}
                if fs == 200:
                    col_id_to_name = {col["id"]: col["title"]
                                      for col in sheet.get("columns", [])}
                full, fr = fetch_row(VEHICLES_SHEET_ID, updated[0]["id"])
                if fr == 200:
                    self._send_json(
                        parse_vehicle_row_dynamic(full, col_id_to_name))
                    return
            self._send_json({"message": "Mezzo aggiornato"})
        else:
            self._send_json({"error": result}, status)


    # ================================================================
    # REVISIONI / DOCUMENTI
    # ================================================================

    def _get_revisioni(self):
        result, status = fetch_sheet(REVISIONI_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_revisione_row(r)
                         for r in result.get("rows", [])])

    def _create_revisione(self):
        data  = self._read_body()
        cells = build_revisione_cells(data)
        titolo = ((data.get("Nome Asset") or data.get("ID Mezzo") or "Nuovo")
                  + " – " + (data.get("Tipo Documento") or ""))
        cells.insert(0, {"columnId": REVISIONI_COLS["Titolo"], "value": titolo})
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{REVISIONI_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(REVISIONI_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(REVISIONI_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_revisione_row(full), 201); return
            self._send_json({"message": "Riga creata", "_row_id": None}, 201)
        else:
            self._send_json({"error": translate_revisione_error(result)}, status)

    def _update_revisione(self, row_id: int):
        data  = self._read_body()
        cells = build_revisione_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{REVISIONI_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(REVISIONI_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(REVISIONI_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_revisione_row(full)); return
            self._send_json({"message": "Riga aggiornata"})
        else:
            self._send_json({"error": translate_revisione_error(result)}, status)


    # ================================================================
    # RIFORNIMENTI
    # ================================================================

    def _get_rifornimenti(self):
        result, status = fetch_sheet(RIFORNIMENTI_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_rifornimento_row(r)
                         for r in result.get("rows", [])])

    def _create_rifornimento(self):
        data  = self._read_body()
        cells = build_rifornimento_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{RIFORNIMENTI_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(RIFORNIMENTI_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(RIFORNIMENTI_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_rifornimento_row(full), 201); return
            self._send_json({"message": "Riga creata", "_row_id": None}, 201)
        else:
            self._send_json({"error": translate_rifornimento_error(result)}, status)

    def _update_rifornimento(self, row_id: int):
        data  = self._read_body()
        cells = build_rifornimento_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{RIFORNIMENTI_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(RIFORNIMENTI_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(RIFORNIMENTI_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_rifornimento_row(full)); return
            self._send_json({"message": "Riga aggiornata"})
        else:
            self._send_json({"error": translate_rifornimento_error(result)}, status)


    # ================================================================
    # PERSONALE
    # ================================================================

    def _get_personale(self):
        """GET /api/personale?email=...  → {nome, email}  (login lookup)."""
        qs    = parse_qs(urlparse(self.path).query)
        email = (qs.get("email") or [""])[0].strip().lower()

        result, status = fetch_sheet(PERSONALE_SHEET_ID,
                                     use_cache=True)
        if status != 200:
            self._send_json({"error": result}, status); return

        found = find_personale_by_email(result.get("rows", []), email)
        if found:
            self._send_json(found)
        else:
            self._send_json({"nome": "", "email": email})

    def _get_personale_all(self):
        """GET /api/personale/all  → lista completa dipendenti."""
        result, status = fetch_sheet(PERSONALE_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_personale_row(r)
                         for r in result.get("rows", [])])

    def _create_personale(self):
        data  = self._read_body()
        cells = build_personale_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{PERSONALE_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(PERSONALE_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(PERSONALE_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_personale_row(full), 201); return
            self._send_json({"message": "Dipendente creato", "_row_id": None}, 201)
        else:
            self._send_json({"error": result}, status)

    def _update_personale(self, row_id: int):
        data  = self._read_body()
        cells = build_personale_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{PERSONALE_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(PERSONALE_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(PERSONALE_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_personale_row(full)); return
            self._send_json({"message": "Dipendente aggiornato"})
        else:
            self._send_json({"error": result}, status)


    # ================================================================
    # FORNITORI
    # ================================================================

    def _get_fornitori(self):
        result, status = fetch_sheet(FORNITORI_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_fornitore_row(r)
                         for r in result.get("rows", [])])

    def _create_fornitore(self):
        data  = self._read_body()
        cells = build_fornitore_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{FORNITORI_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(FORNITORI_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(FORNITORI_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_fornitore_row(full), 201); return
            self._send_json({"message": "Fornitore creato", "_row_id": None}, 201)
        else:
            self._send_json({"error": result}, status)

    def _update_fornitore(self, row_id: int):
        data  = self._read_body()
        cells = build_fornitore_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{FORNITORI_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(FORNITORI_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(FORNITORI_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_fornitore_row(full)); return
            self._send_json({"message": "Fornitore aggiornato"})
        else:
            self._send_json({"error": result}, status)


    # ================================================================
    # SERBATOI
    # ================================================================

    def _get_serbatoi(self):
        result, status = fetch_sheet(SERBATOI_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_serbatoio_row(r)
                         for r in result.get("rows", [])])

    def _create_serbatoio(self):
        data  = self._read_body()
        cells = build_serbatoio_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{SERBATOI_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(SERBATOI_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(SERBATOI_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_serbatoio_row(full), 201); return
            self._send_json({"message": "Serbatoio creato", "_row_id": None}, 201)
        else:
            self._send_json({"error": result}, status)

    def _update_serbatoio(self, row_id: int):
        data  = self._read_body()
        cells = build_serbatoio_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{SERBATOI_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(SERBATOI_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(SERBATOI_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_serbatoio_row(full)); return
            self._send_json({"message": "Serbatoio aggiornato"})
        else:
            self._send_json({"error": result}, status)


    # ================================================================
    # RICARICHE SERBATOI
    # ================================================================

    def _create_ricarica_srb(self):
        data  = self._read_body()
        cells = build_ricarica_srb_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{RICARICHE_SRB_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(RICARICHE_SRB_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(RICARICHE_SRB_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_ricarica_srb_row(full), 201); return
            self._send_json({"message": "Ricarica registrata", "_row_id": None}, 201)
        else:
            self._send_json({"error": result}, status)


    # ================================================================
    # LETTURE SERBATOI
    # ================================================================

    def _get_letture_srb(self):
        result, status = fetch_sheet(LETTURE_SRB_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_lettura_srb_row(r)
                         for r in result.get("rows", [])])

    def _create_lettura_srb(self):
        data  = self._read_body()
        cells = build_lettura_srb_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{LETTURE_SRB_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(LETTURE_SRB_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(LETTURE_SRB_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_lettura_srb_row(full), 201); return
            self._send_json({"message": "Lettura registrata", "_row_id": None}, 201)
        else:
            self._send_json({"error": result}, status)


    # ================================================================
    # CONTATORI
    # ================================================================

    def _get_contatori(self):
        result, status = fetch_sheet(CONTATORI_SHEET_ID)
        if status != 200:
            self._send_json({"error": result}, status); return
        self._send_json([parse_contatore_row(r)
                         for r in result.get("rows", [])])

    def _create_contatore(self):
        data  = self._read_body()
        cells = build_contatore_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("POST",
            f"/sheets/{CONTATORI_SHEET_ID}/rows",
            [{"toTop": False, "cells": cells}])

        if status in (200, 201):
            invalidate_sheet_cache(CONTATORI_SHEET_ID)
            created = result.get("result", [])
            if created:
                full, fs = fetch_row(CONTATORI_SHEET_ID, created[0]["id"])
                if fs == 200:
                    self._send_json(parse_contatore_row(full), 201); return
            self._send_json({"message": "Contatore creato", "_row_id": None}, 201)
        else:
            self._send_json({"error": result}, status)

    def _update_contatore(self, row_id: int):
        data  = self._read_body()
        cells = build_contatore_cells(data)
        if not cells:
            self._send_json({"error": "Nessun campo valido"}, 400); return

        result, status = ss_request("PUT",
            f"/sheets/{CONTATORI_SHEET_ID}/rows",
            [{"id": row_id, "cells": cells}])

        if status == 200:
            invalidate_sheet_cache(CONTATORI_SHEET_ID)
            updated = result.get("result", [])
            if updated:
                full, fs = fetch_row(CONTATORI_SHEET_ID, updated[0]["id"])
                if fs == 200:
                    self._send_json(parse_contatore_row(full)); return
            self._send_json({"message": "Contatore aggiornato"})
        else:
            self._send_json({"error": result}, status)


    # ================================================================
    # ALLEGATI (condiviso da tutti i moduli)
    # ================================================================

    def _attach_file(self, row_id: int, sheet_id: int):
        data         = self._read_body()
        filename     = data.get("filename", "allegato")
        content_type = data.get("contentType", "application/octet-stream")
        b64          = data.get("data", "")

        result, status = attach_file_to_row(
            sheet_id, row_id, filename, content_type, b64)
        self._send_json(result, status if status != 200 else 200)


# ================================================================
# AVVIO
# ================================================================

if __name__ == "__main__":
    import os as _os
    _is_production = _os.environ.get("ENVIRONMENT", "").lower() in ("production", "prod")

    if not _is_production:
        # ── Dev locale: mostra IP LAN per test da telefono ────────
        try:
            _s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            _s.connect(("8.8.8.8", 80))
            LOCAL_IP = _s.getsockname()[0]
            _s.close()
        except Exception:
            LOCAL_IP = "127.0.0.1"
        print()
        print("  🚀  Gestionale Mezzi – server di SVILUPPO")
        print(f"       PC/Browser : http://localhost:{PORT}")
        print(f"       Telefono   : http://{LOCAL_IP}:{PORT}")
        print(f"       File HTML  : {HTML_FILE}")
        print(f"       Cache TTL  : {__import__('config').CACHE_TTL_SECONDS}s")
        print("       Premi  CTRL+C  per fermare")
        print()
    else:
        print(f"[gestionale-mezzi] avvio in PRODUZIONE su 0.0.0.0:{PORT}")

    # ThreadingHTTPServer gestisce richieste concorrenti (essenziale in produzione)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  ✅  Server fermato.")
