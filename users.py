#!/usr/bin/env python3
"""
users.py – Gestionale Mezzi
============================
Gestione utenti con SQLite + PBKDF2-SHA256.
Nessuna dipendenza esterna – solo stdlib.

Schema tabelle
--------------
users:
    id          INTEGER PK
    email       TEXT UNIQUE
    password_hash TEXT  (salt:key, PBKDF2-SHA256, 260000 iter)
    nome        TEXT
    ruolo       TEXT    (admin | operatore)
    attivo      INTEGER (1 = attivo, 0 = disabilitato)
    created_at  TEXT    (ISO datetime)

sessions:
    token       TEXT PK   (64 char hex, secrets.token_hex(32))
    user_id     INTEGER FK
    created_at  TEXT
    expires_at  TEXT      (ISO datetime, default +30 giorni)
    device_name TEXT      (browser/user-agent abbreviato)
    last_seen   TEXT

webauthn_credentials:
    id             INTEGER PK
    user_id        INTEGER FK
    credential_id  TEXT   (base64url, unico per dispositivo)
    public_key_der TEXT   (base64, chiave pubblica DER – per verifica firma)
    sign_count     INTEGER (replay protection)
    device_label   TEXT   (es. "iPhone Face ID")
    created_at     TEXT

screen_permissions:
    user_id   INTEGER FK
    screen_id TEXT          (es. "manutenzioni", "veicoli", ...)
    allowed   INTEGER       (1 = accesso consentito, 0 = bloccato)
    PRIMARY KEY (user_id, screen_id)
"""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

# ── DB path: stessa directory dei file Python, oppure /tmp come fallback ──
def _resolve_db_path() -> str:
    """
    Restituisce il percorso del database SQLite.
    Prima prova la directory degli script Python (caso normale).
    Se il filesystem non supporta SQLite (es. FUSE/NFS), usa /tmp.
    La variabile d'ambiente GESTIONALE_DB_PATH sovrascrive tutto.
    """
    if os.environ.get("GESTIONALE_DB_PATH"):
        return os.environ["GESTIONALE_DB_PATH"]
    default = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.db")
    # Verifica se il filesystem supporta SQLite
    test_path = default + ".probe"
    try:
        conn = sqlite3.connect(test_path)
        conn.execute("CREATE TABLE IF NOT EXISTS _probe (x INTEGER)")
        conn.commit()
        conn.close()
        try:
            os.remove(test_path)
        except OSError:
            pass
        return default
    except sqlite3.OperationalError:
        # Filesystem non compatibile → usa directory temporanea
        import tempfile
        tmp = os.path.join(tempfile.gettempdir(), "gestionale_users.db")
        import warnings
        warnings.warn(
            f"SQLite non supportato in {os.path.dirname(default)}. "
            f"DB spostato in {tmp}. Imposta GESTIONALE_DB_PATH per un percorso stabile.",
            RuntimeWarning, stacklevel=1
        )
        return tmp

DB_PATH = _resolve_db_path()

# ── Durata sessione ─────────────────────────────────────────────
SESSION_DAYS = 30

# ── Ruoli validi ────────────────────────────────────────────────
ROLE_ADMIN     = "admin"
ROLE_OPERATORE = "operatore"
VALID_ROLES    = {ROLE_ADMIN, ROLE_OPERATORE}

# ── Password hashing: PBKDF2-HMAC-SHA256, 260000 iterazioni ─────
PBKDF2_ITERATIONS = 260_000
PBKDF2_HASH       = "sha256"

# ── Schermate controllabili tramite permessi ────────────────────
ALL_SCREENS = [
    "home",
    "mezzi-hub",       "veicoli",
    "manutenzioni-hub","manutenzioni",
    "documenti-hub",   "documenti",
    "rifornimenti-hub","rifornimenti",
    "personale-hub",   "personale",
    "contatori-hub",   "contatori",
    "serbatoi-hub",    "serbatoi",
    "fornitori-hub",   "fornitori",
    "ricambi-hub",     "ricambi",
    "spostamenti-hub", "spostamenti",
    "spec-tecniche",
    "report",
]

# ── Label leggibili per le schermate ────────────────────────────
SCREEN_LABELS = {
    "home":             "Home / Dashboard",
    "mezzi-hub":        "Hub Mezzi",
    "veicoli":          "Lista Veicoli",
    "manutenzioni-hub": "Hub Manutenzioni",
    "manutenzioni":     "Lista Manutenzioni",
    "documenti-hub":    "Hub Documenti",
    "documenti":        "Lista Documenti",
    "rifornimenti-hub": "Hub Rifornimenti",
    "rifornimenti":     "Lista Rifornimenti",
    "personale-hub":    "Hub Personale",
    "personale":        "Lista Personale",
    "contatori-hub":    "Hub Contatori",
    "contatori":        "Lista Contatori",
    "serbatoi-hub":     "Hub Serbatoi",
    "serbatoi":         "Lista Serbatoi",
    "fornitori-hub":    "Hub Fornitori",
    "fornitori":        "Lista Fornitori",
    "ricambi-hub":       "Hub Ricambi",
    "ricambi":           "Lista Ricambi",
    "spostamenti-hub":   "Hub Spostamenti",
    "spostamenti":       "Lista Spostamenti",
    "spec-tecniche":     "Specifiche Tecniche",
    "report":            "Report",
}


# ================================================================
# INIZIALIZZAZIONE DATABASE
# ================================================================

def _get_conn() -> sqlite3.Connection:
    """Apre la connessione SQLite con gestione robusta del filesystem."""
    # Rimuovi file DB corrotto (vuoto oppure non SQLite valido)
    if os.path.exists(DB_PATH):
        sz = os.path.getsize(DB_PATH)
        corrupt = False
        if sz == 0:
            corrupt = True
        elif sz > 0:
            # Controlla magic bytes SQLite ("SQLite format 3\x00")
            try:
                with open(DB_PATH, "rb") as f:
                    header = f.read(16)
                if not header.startswith(b"SQLite format 3"):
                    corrupt = True
            except OSError:
                pass
        if corrupt:
            try:
                os.remove(DB_PATH)
            except OSError:
                pass   # non rimuovibile: si tenta apertura

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # WAL mode migliora le performance ma non è supportato su tutti i filesystem
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except Exception:
        pass   # fallback silenzioso al journal mode default (DELETE)

    try:
        conn.execute("PRAGMA foreign_keys=ON")
    except Exception:
        pass

    return conn


def init_db() -> None:
    """Crea le tabelle se non esistono e inserisce gli utenti seed."""
    conn = _get_conn()
    c = conn.cursor()

    # Tabelle base (senza foreign keys per compatibilità con ambienti senza WAL)
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT    NOT NULL,
            nome          TEXT    NOT NULL,
            ruolo         TEXT    NOT NULL DEFAULT 'operatore',
            attivo        INTEGER NOT NULL DEFAULT 1,
            created_at    TEXT    NOT NULL
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            token       TEXT    PRIMARY KEY,
            user_id     INTEGER NOT NULL,
            created_at  TEXT    NOT NULL,
            expires_at  TEXT    NOT NULL,
            device_name TEXT    NOT NULL DEFAULT '',
            last_seen   TEXT    NOT NULL
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS webauthn_credentials (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id         INTEGER NOT NULL,
            credential_id   TEXT    NOT NULL UNIQUE,
            public_key_der  TEXT    NOT NULL,
            sign_count      INTEGER NOT NULL DEFAULT 0,
            device_label    TEXT    NOT NULL DEFAULT '',
            created_at      TEXT    NOT NULL
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS screen_permissions (
            user_id   INTEGER NOT NULL,
            screen_id TEXT    NOT NULL,
            allowed   INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (user_id, screen_id)
        )
    """)

    # Indici opzionali
    try:
        c.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_wa_user ON webauthn_credentials(user_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_perm_user ON screen_permissions(user_id)")
    except Exception:
        pass

    conn.commit()

    # ── Seed admin iniziale ──────────────────────────────────────
    existing = c.execute("SELECT id FROM users WHERE email = ?",
                         ("admin@esterminal.com",)).fetchone()
    if not existing:
        _create_user_internal(conn,
            email    = "admin@esterminal.com",
            password = "Admin2025!",
            nome     = "Amministratore",
            ruolo    = ROLE_ADMIN)

    # ── Seed Emanuele Pastorello ─────────────────────────────────
    existing2 = c.execute("SELECT id FROM users WHERE email = ?",
                          ("pastorello.e@islaship.com",)).fetchone()
    if not existing2:
        _create_user_internal(conn,
            email    = "pastorello.e@islaship.com",
            password = "Esterminal2025!",
            nome     = "Emanuele Pastorello",
            ruolo    = ROLE_ADMIN)

    conn.close()


# ================================================================
# PASSWORD UTILITIES
# ================================================================

def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256 con salt casuale. Ritorna 'salt_hex:key_hex'."""
    salt = os.urandom(32)
    key  = hashlib.pbkdf2_hmac(PBKDF2_HASH, password.encode("utf-8"),
                                salt, PBKDF2_ITERATIONS)
    return salt.hex() + ":" + key.hex()


def verify_password(stored_hash: str, provided_password: str) -> bool:
    """Verifica timing-safe una password contro l'hash memorizzato."""
    try:
        salt_hex, key_hex = stored_hash.split(":")
        salt = bytes.fromhex(salt_hex)
        key  = hashlib.pbkdf2_hmac(PBKDF2_HASH,
                                    provided_password.encode("utf-8"),
                                    salt, PBKDF2_ITERATIONS)
        return secrets.compare_digest(key.hex(), key_hex)
    except Exception:
        return False


# ================================================================
# CRUD UTENTI
# ================================================================

def _create_user_internal(conn: sqlite3.Connection,
                          email: str, password: str,
                          nome: str, ruolo: str) -> int:
    """Inserimento diretto (usato da init_db per il seed)."""
    ph  = hash_password(password)
    now = _now_iso()
    cur = conn.execute(
        "INSERT INTO users (email, password_hash, nome, ruolo, attivo, created_at) "
        "VALUES (?, ?, ?, ?, 1, ?)",
        (email.strip().lower(), ph, nome.strip(), ruolo, now)
    )
    conn.commit()
    return cur.lastrowid


def create_user(email: str, password: str, nome: str,
                ruolo: str = ROLE_OPERATORE) -> dict:
    """
    Crea un nuovo utente. Ritorna il dict utente o lancia ValueError.
    Solo admin può chiamare questa funzione (controllo da server.py).
    """
    email = email.strip().lower()
    if not email or not password or not nome:
        raise ValueError("email, password e nome sono obbligatori")
    if ruolo not in VALID_ROLES:
        raise ValueError(f"Ruolo non valido: {ruolo}. Valori: {VALID_ROLES}")
    if len(password) < 8:
        raise ValueError("La password deve essere lunga almeno 8 caratteri")

    conn = _get_conn()
    try:
        existing = conn.execute("SELECT id FROM users WHERE email = ?",
                                (email,)).fetchone()
        if existing:
            raise ValueError(f"Esiste già un utente con email {email}")
        uid = _create_user_internal(conn, email, password, nome, ruolo)
        return get_user_by_id(uid)
    finally:
        conn.close()


def get_user_by_email(email: str) -> dict | None:
    conn = _get_conn()
    row  = conn.execute(
        "SELECT id, email, password_hash, nome, ruolo, attivo FROM users WHERE email = ?",
        (email.strip().lower(),)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_user_by_id(user_id: int) -> dict | None:
    conn = _get_conn()
    row  = conn.execute(
        "SELECT id, email, nome, ruolo, attivo, created_at FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def list_users() -> list:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT id, email, nome, ruolo, attivo, created_at FROM users ORDER BY id"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_user(user_id: int, **fields) -> dict | None:
    """
    Aggiorna nome, ruolo, attivo o password di un utente.
    fields accettati: nome, ruolo, attivo, password (new clear-text).
    """
    allowed = {"nome", "ruolo", "attivo", "password"}
    updates = {}
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "password":
            if len(v) < 8:
                raise ValueError("Password troppo corta (min 8 caratteri)")
            updates["password_hash"] = hash_password(v)
        elif k == "ruolo" and v not in VALID_ROLES:
            raise ValueError(f"Ruolo non valido: {v}")
        else:
            updates[k] = v

    if not updates:
        return get_user_by_id(user_id)

    set_clause = ", ".join(f"{col} = ?" for col in updates)
    values     = list(updates.values()) + [user_id]
    conn = _get_conn()
    conn.execute(f"UPDATE users SET {set_clause} WHERE id = ?", values)
    conn.commit()
    conn.close()
    return get_user_by_id(user_id)


# ================================================================
# SESSIONI
# ================================================================

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _expires_iso(days: int = SESSION_DAYS) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def create_session(user_id: int, device_name: str = "") -> str:
    """Genera un token di sessione e lo salva. Ritorna il token."""
    token = secrets.token_hex(32)
    now   = _now_iso()
    conn  = _get_conn()
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at, device_name, last_seen) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (token, user_id, now, _expires_iso(), device_name, now)
    )
    conn.commit()
    conn.close()
    return token


def validate_session(token: str) -> dict | None:
    """
    Controlla validità del token.
    Aggiorna last_seen se valido. Ritorna user dict o None.
    """
    if not token or len(token) != 64:
        return None
    conn = _get_conn()
    row  = conn.execute(
        """SELECT s.token, s.expires_at, u.id, u.email, u.nome, u.ruolo, u.attivo
           FROM sessions s
           JOIN users u ON u.id = s.user_id
           WHERE s.token = ?""",
        (token,)
    ).fetchone()
    if not row:
        conn.close()
        return None

    # Controlla scadenza
    try:
        exp = datetime.fromisoformat(row["expires_at"])
        if datetime.now(timezone.utc) > exp:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            conn.close()
            return None
    except Exception:
        pass

    # Utente disabilitato
    if not row["attivo"]:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        conn.close()
        return None

    # Aggiorna last_seen
    conn.execute("UPDATE sessions SET last_seen = ? WHERE token = ?",
                 (_now_iso(), token))
    conn.commit()
    conn.close()

    return {
        "id":    row["id"],
        "email": row["email"],
        "nome":  row["nome"],
        "ruolo": row["ruolo"],
    }


def revoke_session(token: str) -> None:
    conn = _get_conn()
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()
    conn.close()


def revoke_all_sessions(user_id: int) -> None:
    conn = _get_conn()
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


# ================================================================
# WEBAUTHN CREDENTIALS
# ================================================================

def store_webauthn_credential(user_id: int, credential_id: str,
                               public_key_der: str, sign_count: int,
                               device_label: str = "") -> None:
    conn = _get_conn()
    conn.execute(
        """INSERT OR REPLACE INTO webauthn_credentials
           (user_id, credential_id, public_key_der, sign_count, device_label, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user_id, credential_id, public_key_der, sign_count,
         device_label, _now_iso())
    )
    conn.commit()
    conn.close()


def get_webauthn_credential(credential_id: str) -> dict | None:
    conn = _get_conn()
    row  = conn.execute(
        """SELECT wc.*, u.id as uid, u.email, u.nome, u.ruolo, u.attivo
           FROM webauthn_credentials wc
           JOIN users u ON u.id = wc.user_id
           WHERE wc.credential_id = ?""",
        (credential_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_webauthn_credentials_for_user(user_id: int) -> list:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT id, credential_id, device_label, created_at FROM webauthn_credentials "
        "WHERE user_id = ? ORDER BY created_at DESC",
        (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_webauthn_sign_count(credential_id: str, new_count: int) -> None:
    conn = _get_conn()
    conn.execute(
        "UPDATE webauthn_credentials SET sign_count = ? WHERE credential_id = ?",
        (new_count, credential_id)
    )
    conn.commit()
    conn.close()


def delete_webauthn_credential(credential_id: str, user_id: int) -> bool:
    conn = _get_conn()
    cur  = conn.execute(
        "DELETE FROM webauthn_credentials WHERE credential_id = ? AND user_id = ?",
        (credential_id, user_id)
    )
    conn.commit()
    conn.close()
    return cur.rowcount > 0


# ================================================================
# PERMESSI SCHERMATE
# ================================================================

def get_user_permissions(user_id: int) -> dict:
    """
    Ritorna {screen_id: bool} per un utente.
    Le schermate non presenti in DB vengono considerate consentite (default True).
    """
    conn = _get_conn()
    rows = conn.execute(
        "SELECT screen_id, allowed FROM screen_permissions WHERE user_id = ?",
        (user_id,)
    ).fetchall()
    conn.close()
    # Default: tutte consentite; applica override dal DB
    perms = {s: True for s in ALL_SCREENS}
    for row in rows:
        if row["screen_id"] in perms:
            perms[row["screen_id"]] = bool(row["allowed"])
    return perms


def set_user_permissions(user_id: int, permissions: dict) -> None:
    """
    Upsert dei permessi per un utente.
    permissions = {screen_id: bool}
    """
    conn = _get_conn()
    for screen_id, allowed in permissions.items():
        if screen_id not in ALL_SCREENS:
            continue
        conn.execute(
            """INSERT INTO screen_permissions (user_id, screen_id, allowed)
               VALUES (?, ?, ?)
               ON CONFLICT(user_id, screen_id) DO UPDATE SET allowed = excluded.allowed""",
            (user_id, screen_id, 1 if allowed else 0)
        )
    conn.commit()
    conn.close()


def get_all_permissions() -> dict:
    """
    Ritorna {user_id: {screen_id: bool}} per tutti gli utenti attivi.
    Gli admin hanno sempre tutto True (non vengono salvati permessi per loro).
    """
    conn = _get_conn()
    users = conn.execute(
        "SELECT id, ruolo FROM users WHERE attivo = 1"
    ).fetchall()
    result = {}
    for user in users:
        uid   = user["id"]
        ruolo = user["ruolo"]
        if ruolo == ROLE_ADMIN:
            result[uid] = {s: True for s in ALL_SCREENS}
        else:
            rows = conn.execute(
                "SELECT screen_id, allowed FROM screen_permissions WHERE user_id = ?",
                (uid,)
            ).fetchall()
            perms = {s: True for s in ALL_SCREENS}
            for row in rows:
                if row["screen_id"] in perms:
                    perms[row["screen_id"]] = bool(row["allowed"])
            result[uid] = perms
    conn.close()
    return result


# ================================================================
# PULIZIA SESSIONI SCADUTE (chiamata periodica opzionale)
# ================================================================

def cleanup_expired_sessions() -> int:
    """Rimuove sessioni scadute. Ritorna il numero di righe eliminate."""
    conn = _get_conn()
    cur  = conn.execute(
        "DELETE FROM sessions WHERE expires_at < ?",
        (_now_iso(),)
    )
    conn.commit()
    conn.close()
    return cur.rowcount
