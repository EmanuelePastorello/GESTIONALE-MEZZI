#!/usr/bin/env python3
"""
auth.py – Gestionale Mezzi
============================
Layer di autenticazione e controllo accessi.

FLUSSO
------
1. Client chiama POST /api/auth/login con {email, password}
2. Server verifica credenziali → restituisce {token, user, expires_at}
3. Client salva token in localStorage
4. Ogni richiesta successiva include 'Authorization: Bearer <token>'
5. check_auth(headers) valida il token e restituisce il dict utente
6. require_role() verifica che l'utente abbia il ruolo necessario

GERARCHIA RUOLI
---------------
  operatore < admin
  - operatore: lettura tutto + scrittura manutenzioni/rifornimenti/letture/ricariche
  - admin: accesso completo + gestione utenti
"""
from __future__ import annotations

from users import validate_session, ROLE_ADMIN, ROLE_OPERATORE

# ── Gerarchia numerica (più alto = più permessi) ─────────────────
_ROLE_LEVEL = {
    ROLE_OPERATORE: 1,
    ROLE_ADMIN:     2,
}

# ── Risorse che l'operatore può scrivere (POST/PUT) ───────────────
OPERATORE_WRITE_ALLOWED = {
    "manutenzioni",
    "rifornimenti",
    "letture",
    "ricariche",
    "ricambi",
    "spostamenti",
    "spec-tecniche",
}

# ── Risorse che richiedono admin per scrittura ────────────────────
ADMIN_WRITE_ONLY = {
    "vehicles",
    "revisioni",
    "personale",
    "fornitori",
    "serbatoi",
    "contatori",
    "admin",
}


def check_auth(headers: dict) -> dict | None:
    """
    Estrae e valida il Bearer token dall'header Authorization.
    Ritorna il dict utente {id, email, nome, ruolo} oppure None.
    """
    auth_header = headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header[7:].strip()
    return validate_session(token)   # None se scaduto/invalido


def require_role(user: dict, min_role: str) -> bool:
    """
    Ritorna True se l'utente ha almeno il ruolo `min_role`.
    Esempio:
        if not require_role(user, ROLE_ADMIN):
            self._send_json({"error": "Richiesto ruolo admin"}, 403)
    """
    user_level = _ROLE_LEVEL.get(user.get("ruolo", ""), 0)
    min_level  = _ROLE_LEVEL.get(min_role, 99)
    return user_level >= min_level


def can_write_resource(user: dict, resource: str) -> bool:
    """
    Controlla se l'utente può fare POST/PUT sulla risorsa indicata.
    Admin: sempre sì.
    Operatore: solo sulle risorse in OPERATORE_WRITE_ALLOWED.
    """
    if user.get("ruolo") == ROLE_ADMIN:
        return True
    return resource in OPERATORE_WRITE_ALLOWED
