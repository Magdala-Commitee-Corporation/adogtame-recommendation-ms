"""Eventos que consume el servicio (adog_MS.md §6.5)."""

from collections.abc import Callable
from typing import Any

from recomendacion.almacen import AlmacenTest


def manejadores_de_eventos(almacen: AlmacenTest) -> dict[str, Callable[[dict[str, Any]], None]]:
    """
    `CuentaEliminada` borra el test de esa cuenta de forma definitiva (RN-53). Solo trae `idUsuario`, así
    que el test lleva `idUsuario` y se busca por el índice `PorUsuario`. Es idempotente por naturaleza
    (borrar lo ya borrado no hace nada) y no borra un test guardado después del cambio, por si el evento
    llega tarde tras restaurar la cuenta. `CuentaRestaurada` no se consume: el test no se recupera.
    """

    def cuenta_eliminada(evento: dict[str, Any]) -> None:
        almacen.eliminar_por_usuario(evento["datos"]["idUsuario"], evento["datos"]["fechaCambio"])

    return {"CuentaEliminada": cuenta_eliminada}
