"""
Identidad de la petición. Se lee solo de `event.requestContext.authorizer.lambda` (lo que entrega el
autorizador de sesión de Auth), nunca de lo que envía el cliente.
"""

import json
from collections.abc import Mapping
from typing import Any, TypedDict

from recomendacion.errores import no_autenticado, sin_permiso

ROLES = ("MIEMBRO", "RESCATISTA", "REFUGIO", "ADMINISTRADOR")
# Roles de un Adoptante (manejo_roles.md §3): todos menos REFUGIO.
ROLES_ADOPTANTE = ("MIEMBRO", "RESCATISTA", "ADMINISTRADOR")
COOKIE_SESION = "adog_sesion"
# Orígenes de la aplicación web (dev, producción y el servidor de desarrollo local).
ORIGENES_PERMITIDOS = (
    "https://dev.adogtame.vieerr.xyz",
    "https://adogtame.vieerr.xyz",
    "http://localhost:5173",
)


class Identidad(TypedDict):
    idUsuario: str
    rol: str
    idPersona: str | None
    idRefugio: str | None


def identidad_de_contexto(contexto: Any) -> Identidad | None:
    """Convierte el contexto del autorizador (cadenas, vacías para un visitante) en una identidad o `None`."""
    if not isinstance(contexto, Mapping):
        return None
    campos = ("idUsuario", "rol", "idPersona", "idRefugio")
    if not all(isinstance(contexto.get(c), str) for c in campos):
        return None
    if contexto["rol"] not in ("", *ROLES):
        return None
    if not contexto["idUsuario"] or not contexto["rol"]:
        return None
    return {
        "idUsuario": contexto["idUsuario"],
        "rol": contexto["rol"],
        "idPersona": contexto["idPersona"] or None,
        "idRefugio": contexto["idRefugio"] or None,
    }


def contexto_de_identidad(identidad: Identidad | None) -> dict[str, str]:
    """Operación inversa: lo que el autorizador entrega a API Gateway."""
    return {
        "idUsuario": identidad["idUsuario"] if identidad else "",
        "rol": identidad["rol"] if identidad else "",
        "idPersona": (identidad["idPersona"] or "") if identidad else "",
        "idRefugio": (identidad["idRefugio"] or "") if identidad else "",
    }


def leer_identidad(evento: Mapping[str, Any] | None) -> Identidad | None:
    """Identidad desde el evento de API Gateway; un rol desconocido se trata como visitante y se registra."""
    contexto = (((evento or {}).get("requestContext") or {}).get("authorizer") or {}).get("lambda")
    ident = identidad_de_contexto(contexto)
    if isinstance(contexto, Mapping) and contexto.get("idUsuario") and not ident:
        print(
            json.dumps(
                {"nivel": "warn", "mensaje": "identidad sin rol válido"}, ensure_ascii=False, separators=(",", ":")
            )
        )
    return ident


def exigir_identidad(ident: Identidad | None) -> Identidad:
    """Identidad de la petición o `NO_AUTENTICADO` (401)."""
    if not ident:
        raise no_autenticado()
    return ident


def exigir_adoptante(ident: Identidad | None) -> Identidad:
    """Exige sesión y rol de Adoptante: 401 sin sesión, 403 `SIN_PERMISO` con otro rol."""
    ident = exigir_identidad(ident)
    if ident["rol"] not in ROLES_ADOPTANTE:
        raise sin_permiso()
    return ident


def trae_cookie_de_sesion(cabecera_cookie: str | None) -> bool:
    for parte in (cabecera_cookie or "").split(";"):
        nombre, igual, _ = parte.partition("=")
        if igual and nombre.strip() == COOKIE_SESION:
            return True
    return False


def origen_permitido(metodo: str, origen: str | None, cabecera_cookie: str | None) -> bool:
    """
    Defensa contra CSRF (adog_ARCH.md §4.5) en peticiones que cambian datos (todo menos GET, HEAD y OPTIONS):
    con `Origin` debe estar en la lista; sin `Origin` se permite solo si no trae la cookie de sesión.
    """
    if metodo.upper() in ("GET", "HEAD", "OPTIONS"):
        return True
    if origen:
        return origen in ORIGENES_PERMITIDOS
    return not trae_cookie_de_sesion(cabecera_cookie)
