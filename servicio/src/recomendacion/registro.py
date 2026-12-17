"""
Registro estructurado en JSON, una línea por entrada. Nunca escribe contraseñas, tokens ni cookies, y recorta
correos y teléfonos (RNF-08). Mismo formato que el registro de `@adogtame/shared`.
"""

import json
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

CLAVES_SECRETAS = re.compile(r"pass|contrasena|token|secret|cookie|authorization|hash|apikey|api_key", re.IGNORECASE)
CLAVES_CONTACTO = re.compile(r"correo|email|telefono|phone|para$", re.IGNORECASE)
ORDEN = {"debug": 0, "info": 1, "warn": 2, "error": 3}


def enmascarar_correo(correo: str) -> str:
    local, _, dominio = correo.partition("@")
    return f"{local[:1]}***@{dominio}" if dominio else "***"


def enmascarar_telefono(telefono: str) -> str:
    return f"******{telefono[-2:]}" if len(telefono) > 4 else "***"


def _enmascarar_valor(clave: str, valor: Any) -> Any:
    if CLAVES_SECRETAS.search(clave):
        return "[oculto]"
    if isinstance(valor, str) and CLAVES_CONTACTO.search(clave):
        return enmascarar_correo(valor) if "@" in valor else enmascarar_telefono(valor)
    return limpiar(valor, 0)


def limpiar(valor: Any, nivel: int = 0) -> Any:
    """Copia un valor ocultando secretos y datos de contacto (profundidad máxima 4)."""
    if isinstance(valor, BaseException):
        return {"nombre": type(valor).__name__, "mensaje": str(valor)}
    if not isinstance(valor, dict | list | tuple):
        return valor
    if nivel >= 4:
        return "[...]"
    if isinstance(valor, dict):
        return {str(k): _enmascarar_valor(str(k), v) for k, v in valor.items()}
    return [limpiar(v, nivel + 1) for v in valor]


def fecha_iso(instante: datetime | None = None) -> str:
    """Equivalente a `Date.toISOString()`: UTC con milisegundos y `Z`."""
    instante = (instante or datetime.now(UTC)).astimezone(UTC)
    return instante.strftime("%Y-%m-%dT%H:%M:%S.") + f"{instante.microsecond // 1000:03d}Z"


class Logger:
    def __init__(
        self,
        servicio: str,
        base: dict[str, Any] | None = None,
        escribir: Callable[[str], None] = print,
        nivel_minimo: str | None = None,
    ):
        self.servicio = servicio
        self.base = base or {}
        self.escribir = escribir
        self.nivel_minimo = nivel_minimo or os.environ.get("LOG_LEVEL") or "info"

    def _emitir(self, nivel: str, mensaje: str, campos: dict[str, Any] | None = None) -> None:
        if ORDEN[nivel] < ORDEN.get(self.nivel_minimo, 1):
            return
        entrada = {
            "nivel": nivel,
            "servicio": self.servicio,
            "mensaje": mensaje,
            "fecha": fecha_iso(),
            **limpiar({**self.base, **(campos or {})}),
        }
        self.escribir(json.dumps(entrada, ensure_ascii=False, separators=(",", ":"), default=str))

    def debug(self, mensaje: str, campos: dict[str, Any] | None = None) -> None:
        self._emitir("debug", mensaje, campos)

    def info(self, mensaje: str, campos: dict[str, Any] | None = None) -> None:
        self._emitir("info", mensaje, campos)

    def warn(self, mensaje: str, campos: dict[str, Any] | None = None) -> None:
        self._emitir("warn", mensaje, campos)

    def error(self, mensaje: str, campos: dict[str, Any] | None = None) -> None:
        self._emitir("error", mensaje, campos)

    def con(self, campos: dict[str, Any]) -> "Logger":
        return Logger(self.servicio, {**self.base, **campos}, self.escribir, self.nivel_minimo)


def crear_logger(servicio: str, **opciones: Any) -> Logger:
    return Logger(servicio, **opciones)
