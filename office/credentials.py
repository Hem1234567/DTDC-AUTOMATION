"""Local, encrypted DTDC credential storage.

On Windows the payload is encrypted with the current user's DPAPI key. The
password is never written to config.yaml, logs, events, API responses or the
repository. Non-Windows hosts fall back to a 0600 local file for development.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import stat
import subprocess
import sys
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from .utils import PROJECT_ROOT


SECRETS_DIR = PROJECT_ROOT / ".secrets"
CREDENTIALS_FILE = SECRETS_DIR / "dtdc_credentials.json"
_STORAGE_VERSION = 1


class CredentialError(Exception):
    pass


@dataclass
class Credentials:
    username: str
    password: str
    auto_login: bool = True
    updated_at: Optional[str] = None

    def public(self) -> Dict[str, Any]:
        return {
            "configured": bool(self.username and self.password),
            "username": self.username,
            "auto_login": bool(self.auto_login),
            "updated_at": self.updated_at,
            "storage": "dpapi" if sys.platform == "win32" else "file-permissions",
        }


# --------------------------- Windows DPAPI ---------------------------
if sys.platform == "win32":
    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p


def _dpapi_protect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    buffer = ctypes.create_string_buffer(data)
    blob_in = _DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    blob_out = _DATA_BLOB()
    if not _crypt32.CryptProtectData(
        ctypes.byref(blob_in), "DTDC Office credentials", None, None, None, 0x01, ctypes.byref(blob_out)
    ):
        raise CredentialError(f"Windows DPAPI encryption failed (error {ctypes.get_last_error()}).")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        _kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    buffer = ctypes.create_string_buffer(data)
    blob_in = _DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    blob_out = _DATA_BLOB()
    if not _crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out)
    ):
        raise CredentialError(f"Windows DPAPI decryption failed (error {ctypes.get_last_error()}).")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        _kernel32.LocalFree(blob_out.pbData)


# --------------------------- file helpers ---------------------------
def _credentials_path() -> Path:
    return CREDENTIALS_FILE


def _secure_permissions(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    if sys.platform == "win32":
        user = os.environ.get("USERNAME", "")
        if user:
            try:
                subprocess.run(
                    ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
                    capture_output=True, timeout=5, check=False,
                )
            except Exception:
                pass


def _write_private(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(temp, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
        os.replace(temp, path)
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass
    _secure_permissions(path)


def load_credentials() -> Optional[Credentials]:
    path = _credentials_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        encoded = base64.b64decode(data.get("payload", ""))
        decrypted = _dpapi_unprotect(encoded)
        inner = json.loads(decrypted.decode("utf-8"))
        username = str(inner.get("username", "")).strip()
        password = str(inner.get("password", ""))
        if not username or not password:
            return None
        return Credentials(
            username=username,
            password=password,
            auto_login=bool(data.get("auto_login", True)),
            updated_at=data.get("updated_at"),
        )
    except CredentialError:
        return None
    except Exception:
        return None


def save_credentials(username: str, password: str, auto_login: bool = True) -> Credentials:
    username = str(username or "").strip()
    password = str(password or "")
    if not username:
        raise CredentialError("Enter the DTDC username.")
    if not password:
        existing = load_credentials()
        if existing and existing.username == username:
            password = existing.password
    if not password:
        raise CredentialError("Enter the DTDC password for the first save.")
    inner = json.dumps({"username": username, "password": password}, ensure_ascii=False).encode("utf-8")
    payload = {
        "version": _STORAGE_VERSION,
        "storage": "dpapi" if sys.platform == "win32" else "file-permissions",
        "auto_login": bool(auto_login),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "payload": base64.b64encode(_dpapi_protect(inner)).decode("ascii"),
    }
    _write_private(_credentials_path(), payload)
    return Credentials(
        username=username,
        password=password,
        auto_login=bool(auto_login),
        updated_at=payload["updated_at"],
    )


def clear_credentials() -> None:
    path = _credentials_path()
    for target in (path, path.with_suffix(".tmp")):
        try:
            if target.exists():
                target.unlink()
        except OSError:
            pass


def credential_status() -> Dict[str, Any]:
    creds = load_credentials()
    if not creds:
        return {
            "configured": False,
            "username": "",
            "auto_login": False,
            "updated_at": None,
            "storage": "dpapi" if sys.platform == "win32" else "file-permissions",
        }
    return creds.public()
