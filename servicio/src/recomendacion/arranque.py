"""Conexión de las piezas con el entorno de Lambda (variables de entorno y secretos de SST)."""

import asyncio
from collections.abc import Mapping
from typing import Any

from recomendacion.almacen import AlmacenDynamo
from recomendacion.app import AppDeps, crear_app
from recomendacion.consumidor import crear_consumidor_eventos
from recomendacion.eventos import manejadores_de_eventos
from recomendacion.ia import crear_gemini
from recomendacion.interno import ClienteInterno
from recomendacion.recomendar import DepsRecomendar
from recomendacion.registro import crear_logger


def tope_ia_mes(valor: str | None) -> float | None:
    """`Number(env) || undefined`: un valor ausente, no numérico o cero significa «usar el tope por omisión»."""
    try:
        numero = float(valor) if valor else 0.0
    except ValueError:
        return None
    return numero if numero == numero and numero != 0 else None


def crear_app_desde_entorno(entorno: Mapping[str, str], api_key: str, almacen=None, dogs=None):
    """`api_key` vacía: sin IA, siempre el respaldo con plantillas."""
    log = crear_logger("recommendation")
    dogs = dogs or ClienteInterno("dogs", "recommendation", logger=log, entorno=entorno)

    async def candidatos(args: dict[str, Any]) -> list[dict[str, Any]]:
        return (await asyncio.to_thread(dogs.llamar, "candidatos", args))["perros"]

    return crear_app(
        AppDeps(
            almacen=almacen or AlmacenDynamo(entorno["RECOMMENDATION_TABLE"]),
            stage=entorno.get("STAGE"),
            tope_ia_mes=tope_ia_mes(entorno.get("GEMINI_MAX_CALLS_MONTH")),
            logger=log,
            recomendar=DepsRecomendar(
                candidatos=candidatos,
                ia=crear_gemini(api_key, entorno.get("GEMINI_MODEL") or None) if api_key else None,
                log=lambda evento, datos=None: log.warn(evento, datos),
            ),
        )
    )


def crear_consumidor_desde_entorno(entorno: Mapping[str, str], almacen=None):
    """Consume `CuentaEliminada` del tema de Auth (adog_MS.md §6.5)."""
    almacen = almacen or AlmacenDynamo(entorno["RECOMMENDATION_TABLE"])
    return crear_consumidor_eventos("recommendation", manejadores_de_eventos(almacen))
