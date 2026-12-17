"""Contrato de errores común (adog_MS.md §2.3): `{ codigo, mensaje, detalles? }`."""

from typing import Any

CODIGOS = {
    "VALIDACION": 400,
    "NO_AUTENTICADO": 401,
    "SIN_PERMISO": 403,
    "NO_ENCONTRADO": 404,
    "CONFLICTO": 409,
    "LIMITE_EXCEDIDO": 429,
    "DEPENDENCIA_NO_DISPONIBLE": 503,
    "ERROR_INTERNO": 500,
}


class ApiError(Exception):
    """Error de negocio con estado HTTP, código estable y detalle opcional por campo."""

    def __init__(self, status: int, codigo: str, mensaje: str, detalles: list[dict[str, str]] | None = None):
        super().__init__(mensaje)
        self.status = status
        self.codigo = codigo
        self.mensaje = mensaje
        self.detalles = detalles

    def cuerpo(self) -> dict[str, Any]:
        cuerpo: dict[str, Any] = {"codigo": self.codigo, "mensaje": self.mensaje}
        if self.detalles:
            cuerpo["detalles"] = self.detalles
        return cuerpo


def validacion(mensaje: str = "Los datos enviados no son válidos.", detalles: list[dict[str, str]] | None = None):
    return ApiError(400, "VALIDACION", mensaje, detalles)


def no_autenticado(mensaje: str = "Debes iniciar sesión para continuar."):
    return ApiError(401, "NO_AUTENTICADO", mensaje)


def sin_permiso(mensaje: str = "No tienes permiso para realizar esta acción."):
    return ApiError(403, "SIN_PERMISO", mensaje)


def no_encontrado(mensaje: str = "El recurso no existe."):
    return ApiError(404, "NO_ENCONTRADO", mensaje)


def dependencia_no_disponible(
    estado: int = 503, mensaje: str = "El servicio no está disponible en este momento. Intenta de nuevo."
):
    return ApiError(estado, "DEPENDENCIA_NO_DISPONIBLE", mensaje)


def error_interno():
    return ApiError(500, "ERROR_INTERNO", "Ocurrió un error inesperado.")


def estado_de_codigo(codigo: str) -> int:
    """Estado HTTP de un código del contrato (los desconocidos se tratan como 500)."""
    return CODIGOS.get(codigo, 500)
