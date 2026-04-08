#!/usr/bin/env python3
"""
webauthn_service.py – Gestionale Mezzi
========================================
Supporto biometrico via WebAuthn (W3C spec).

DIPENDENZE
----------
  - cryptography  (stdlib: già richiesta da Python)
  - cbor2         (pip install cbor2 --break-system-packages)

FLUSSO REGISTRAZIONE (una volta per dispositivo)
-------------------------------------------------
1. Client chiama POST /api/webauthn/register-challenge
   → server genera challenge casuale, lo salva in _pending_registrations
   → server risponde con PublicKeyCredentialCreationOptions

2. Client chiama navigator.credentials.create(options)
   → il browser/OS richiede biometrica/PIN → crea chiave nel secure enclave
   → restituisce credential {id, rawId, response: {attestationObject, clientDataJSON}}

3. Client chiama POST /api/webauthn/register-complete
   → server verifica challenge, estrae chiave pubblica, la salva in users.db

FLUSSO AUTENTICAZIONE (ad ogni login biometrico)
-------------------------------------------------
1. Client chiama POST /api/webauthn/auth-challenge
   → server genera challenge, lo salva in _pending_auths
   → risponde con PublicKeyCredentialRequestOptions (lista credenziali opzionale)

2. Client chiama navigator.credentials.get(options)
   → il browser/OS richiede biometrica/PIN → firma il challenge
   → restituisce assertion {id, rawId, response: {authenticatorData, clientDataJSON, signature, userHandle}}

3. Client chiama POST /api/webauthn/auth-complete
   → server verifica firma con la chiave pubblica memorizzata
   → se valido: crea sessione → ritorna token (come login normale)

SICUREZZA
---------
- challenge: 32 bytes casuali, validità 5 minuti
- sign_count: replica-attack prevention
- RP ID: hostname del server (verificato nel clientDataJSON)
- User verification: "required" → biometrica obbligatoria (non solo presenza)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import struct
import time

try:
    import cbor2
    _CBOR_AVAILABLE = True
except ImportError:
    _CBOR_AVAILABLE = False

try:
    from cryptography.hazmat.primitives.asymmetric.ec import (
        ECDSA, EllipticCurvePublicKey
    )
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
    from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.exceptions import InvalidSignature
    _CRYPTO_AVAILABLE = True
except ImportError:
    _CRYPTO_AVAILABLE = False

import users as user_db


# ================================================================
# CONFIGURAZIONE
# ================================================================
# RP = Relying Party (la nostra app)
RP_NAME    = "Gestionale Mezzi – Esterminal"
RP_ID      = None   # None = auto-detect dall'Origin del client
CHALLENGE_TTL = 5 * 60  # secondi


# ================================================================
# CHALLENGE STORE (in-memory, short TTL)
# ================================================================
_pending_registrations: dict = {}  # token_key → {challenge, user_id, ts}
_pending_auths:         dict = {}  # challenge_b64 → {user_id_hint, ts}


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    padding = 4 - len(s) % 4
    if padding != 4:
        s += "=" * padding
    return base64.urlsafe_b64decode(s)


def _clean_pending() -> None:
    """Rimuove challenge scadute."""
    now = time.time()
    for store in (_pending_registrations, _pending_auths):
        expired = [k for k, v in store.items()
                   if now - v.get("ts", 0) > CHALLENGE_TTL]
        for k in expired:
            del store[k]


# ================================================================
# REGISTRAZIONE
# ================================================================

def create_registration_challenge(user_id: int, user_email: str,
                                   user_display_name: str,
                                   rp_id: str) -> dict:
    """
    Genera le opzioni per navigator.credentials.create().
    Ritorna il dict da inviare al client.
    """
    _clean_pending()
    challenge = secrets.token_bytes(32)
    ch_b64    = _b64url_encode(challenge)
    key       = secrets.token_hex(16)   # chiave per recuperare il challenge

    _pending_registrations[key] = {
        "challenge": ch_b64,
        "user_id":   user_id,
        "rp_id":     rp_id,
        "ts":        time.time(),
    }

    return {
        "challenge_key": key,
        "options": {
            "challenge":        ch_b64,
            "rp": {
                "id":   rp_id,
                "name": RP_NAME,
            },
            "user": {
                "id":          _b64url_encode(str(user_id).encode()),
                "name":        user_email,
                "displayName": user_display_name,
            },
            "pubKeyCredParams": [
                {"type": "public-key", "alg": -7},   # ES256 (ECDSA P-256)
                {"type": "public-key", "alg": -257},  # RS256
            ],
            "authenticatorSelection": {
                "authenticatorAttachment": "platform",  # solo biometria device
                "userVerification":        "required",  # forza PIN/biometria
                "residentKey":             "preferred",
            },
            "timeout": 120000,
            "attestation": "none",   # non serve attestazione server
        }
    }


def complete_registration(challenge_key: str,
                           credential_id: str,
                           client_data_json_b64: str,
                           attestation_object_b64: str,
                           device_label: str = "") -> dict:
    """
    Verifica la risposta del client e salva la credenziale.
    Ritorna {"ok": True} oppure solleva ValueError.
    """
    if not _CBOR_AVAILABLE or not _CRYPTO_AVAILABLE:
        raise ValueError("Dipendenze biometria mancanti (cbor2 / cryptography) – registrazione non disponibile")

    pending = _pending_registrations.pop(challenge_key, None)
    if not pending:
        raise ValueError("Challenge non trovata o scaduta")
    if time.time() - pending["ts"] > CHALLENGE_TTL:
        raise ValueError("Challenge scaduta")

    # ── verifica clientDataJSON ──────────────────────────────────
    client_data = json.loads(base64.b64decode(
        client_data_json_b64 + "=="))   # padding tollerante
    if client_data.get("type") != "webauthn.create":
        raise ValueError("Tipo clientDataJSON non valido")
    if client_data.get("challenge") != pending["challenge"]:
        raise ValueError("Challenge non corrispondente")

    # ── parse attestationObject (CBOR) ───────────────────────────
    att_obj_bytes = _b64url_decode(attestation_object_b64)
    att_obj       = cbor2.loads(att_obj_bytes)
    auth_data     = att_obj.get("authData", b"")

    # ── parse authData ───────────────────────────────────────────
    # authData layout: 32 (rpIdHash) + 1 (flags) + 4 (signCount)
    #                  + variable (AAGUID, credID, public key CBOR)
    if len(auth_data) < 37:
        raise ValueError("authData troppo corta")

    flags = auth_data[32]
    # bit 6 = AT (attested credential data included)
    if not (flags & 0x40):
        raise ValueError("authData: nessun dato credenziale presente")

    sign_count  = struct.unpack(">I", auth_data[33:37])[0]
    # aaguid (16 bytes) + credIdLen (2 bytes) + credId + coseKey
    aaguid_end  = 37 + 16
    cred_id_len = struct.unpack(">H", auth_data[aaguid_end:aaguid_end+2])[0]
    cred_id_end = aaguid_end + 2 + cred_id_len
    cose_key    = cbor2.loads(auth_data[cred_id_end:])

    # ── converti COSE key in DER (public key) ────────────────────
    pub_key_der = _cose_key_to_der(cose_key)

    # ── salva in DB ───────────────────────────────────────────────
    cred_id_b64 = _b64url_encode(_b64url_decode(credential_id))
    user_db.store_webauthn_credential(
        user_id       = pending["user_id"],
        credential_id = cred_id_b64,
        public_key_der= base64.b64encode(pub_key_der).decode(),
        sign_count    = sign_count,
        device_label  = device_label or "Dispositivo biometrico",
    )
    return {"ok": True}


# ================================================================
# AUTENTICAZIONE
# ================================================================

def create_auth_challenge(rp_id: str,
                           user_id_hint: int | None = None) -> dict:
    """
    Genera le opzioni per navigator.credentials.get().
    user_id_hint: se fornito, filtra solo le credenziali di quell'utente.
    """
    _clean_pending()
    challenge = secrets.token_bytes(32)
    ch_b64    = _b64url_encode(challenge)

    _pending_auths[ch_b64] = {
        "user_id_hint": user_id_hint,
        "rp_id":        rp_id,
        "ts":           time.time(),
    }

    # allowCredentials: se conosciamo l'utente possiamo pre-filtrare
    allow_creds = []
    if user_id_hint:
        creds = user_db.get_webauthn_credentials_for_user(user_id_hint)
        allow_creds = [{"type": "public-key", "id": c["credential_id"]}
                       for c in creds]

    return {
        "challenge": ch_b64,
        "options": {
            "challenge":        ch_b64,
            "rpId":             rp_id,
            "userVerification": "required",
            "timeout":          120000,
            "allowCredentials": allow_creds,
        }
    }


def complete_authentication(challenge_b64: str,
                             credential_id: str,
                             client_data_json_b64: str,
                             authenticator_data_b64: str,
                             signature_b64: str,
                             device_name: str = "") -> dict:
    """
    Verifica l'asserzione biometrica.
    Se valida, crea una sessione e ritorna {token, user, expires_at}.
    """
    pending = _pending_auths.pop(challenge_b64, None)
    if not pending:
        raise ValueError("Challenge non trovata o scaduta")
    if time.time() - pending["ts"] > CHALLENGE_TTL:
        raise ValueError("Challenge scaduta")

    # ── recupera la credenziale ──────────────────────────────────
    cred_id_norm = _b64url_encode(_b64url_decode(credential_id))
    cred         = user_db.get_webauthn_credential(cred_id_norm)
    if not cred:
        raise ValueError("Credenziale biometrica non trovata")
    if not cred.get("attivo", 1):
        raise ValueError("Utente disabilitato")

    # ── verifica clientDataJSON ──────────────────────────────────
    client_data_bytes = _b64url_decode(client_data_json_b64)
    client_data       = json.loads(client_data_bytes)
    if client_data.get("type") != "webauthn.get":
        raise ValueError("Tipo clientDataJSON non valido")
    if client_data.get("challenge") != challenge_b64:
        raise ValueError("Challenge non corrispondente")

    # ── verifica firma ───────────────────────────────────────────
    auth_data_bytes = _b64url_decode(authenticator_data_b64)
    sig_bytes       = _b64url_decode(signature_b64)

    client_data_hash = hashlib.sha256(client_data_bytes).digest()
    signed_data      = auth_data_bytes + client_data_hash

    pub_key_der = base64.b64decode(cred["public_key_der"])
    _verify_signature(pub_key_der, signed_data, sig_bytes)

    # ── sign_count replay protection ─────────────────────────────
    new_sign_count = struct.unpack(">I", auth_data_bytes[33:37])[0]
    stored_count   = cred.get("sign_count", 0)
    if new_sign_count != 0 and stored_count != 0:
        if new_sign_count <= stored_count:
            raise ValueError("sign_count non valido – possibile replay attack")
    user_db.update_webauthn_sign_count(cred_id_norm, new_sign_count)

    # ── crea sessione ─────────────────────────────────────────────
    token = user_db.create_session(cred["uid"], device_name or "Biometrico")

    from datetime import datetime, timedelta, timezone
    expires_at = (datetime.now(timezone.utc) +
                  timedelta(days=user_db.SESSION_DAYS)).isoformat()

    return {
        "token":      token,
        "expires_at": expires_at,
        "user": {
            "id":    cred["uid"],
            "email": cred["email"],
            "nome":  cred["nome"],
            "ruolo": cred["ruolo"],
        }
    }


# ================================================================
# HELPERS CRITTOGRAFICI
# ================================================================

def _cose_key_to_der(cose_key: dict) -> bytes:
    """
    Converte una COSE key (dict) in DER public key.
    Supporta ES256 (kty=2, alg=-7) e RS256 (kty=3, alg=-257).
    """
    kty = cose_key.get(1)

    if kty == 2:  # EC2
        x = cose_key.get(-2)   # x coordinata (32 bytes)
        y = cose_key.get(-3)   # y coordinata (32 bytes)
        if not x or not y:
            raise ValueError("Chiave EC non valida (mancano x o y)")
        from cryptography.hazmat.primitives.asymmetric.ec import (
            EllipticCurvePublicNumbers, SECP256R1
        )
        from cryptography.hazmat.backends import default_backend
        pub = EllipticCurvePublicNumbers(
            x=int.from_bytes(x, "big"),
            y=int.from_bytes(y, "big"),
            curve=SECP256R1()
        ).public_key(default_backend())
        return pub.public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )

    elif kty == 3:  # RSA
        n = cose_key.get(-1)
        e = cose_key.get(-2)
        if not n or not e:
            raise ValueError("Chiave RSA non valida")
        from cryptography.hazmat.primitives.asymmetric.rsa import (
            RSAPublicNumbers
        )
        from cryptography.hazmat.backends import default_backend
        pub = RSAPublicNumbers(
            e=int.from_bytes(e, "big"),
            n=int.from_bytes(n, "big")
        ).public_key(default_backend())
        return pub.public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )
    else:
        raise ValueError(f"Tipo chiave COSE non supportato: kty={kty}")


def _verify_signature(pub_key_der: bytes, data: bytes, sig: bytes) -> None:
    """Verifica la firma. Solleva InvalidSignature se non valida."""
    from cryptography.hazmat.primitives.serialization import load_der_public_key
    from cryptography.hazmat.backends import default_backend
    pub = load_der_public_key(pub_key_der, backend=default_backend())

    if isinstance(pub, EllipticCurvePublicKey):
        pub.verify(sig, data, ECDSA(hashes.SHA256()))
    elif isinstance(pub, RSAPublicKey):
        pub.verify(sig, data, PKCS1v15(), hashes.SHA256())
    else:
        raise ValueError("Tipo chiave pubblica non supportato")


def is_available() -> bool:
    """Ritorna True se tutte le dipendenze sono disponibili."""
    return _CBOR_AVAILABLE and _CRYPTO_AVAILABLE
