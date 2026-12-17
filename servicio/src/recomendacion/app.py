"""
API HTTP del servicio `Recommendation` (adog_MS.md §6.3). FastAPI en una sola Lambda (con Mangum); la
identidad llega del autorizador de sesión, nunca del cliente. La misma app corre en las pruebas con `TestClient`.

Contrato de errores y comportamiento base iguales a `crearApp` de `@adogtame/shared`: cuerpo
`{ codigo, mensaje, detalles? }`, comprobación de `Origin` contra CSRF en peticiones que cambian datos y 404
con el contrato de errores para rutas o métodos que no existen (nunca 405).
"""

import asyncio
import json
import traceback
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from recomendacion.almacen import AlmacenTest
from recomendacion.dominio import validar_test
from recomendacion.errores import ApiError, error_interno, no_encontrado, sin_permiso, validacion
from recomendacion.identidad import (
    Identidad,
    exigir_adoptante,
    exigir_identidad,
    leer_identidad,
    origen_permitido,
)
from recomendacion.recomendar import DepsRecomendar, generar_recomendaciones
from recomendacion.registro import Logger, crear_logger, fecha_iso
from recomendacion.tipos import RespuestasTest, TestGuardado

TOPE_IA_MES_POR_OMISION = 1500


@dataclass
class AppDeps:
    almacen: AlmacenTest
    # Candidatos de `Dogs`, la IA y el tope; ver `DepsRecomendar`.
    recomendar: DepsRecomendar
    stage: str | None = None
    # Tope de llamadas a la IA por mes (RNF-18).
    tope_ia_mes: float | None = None
    logger: Logger | None = None


def _solo_respuestas(guardado: dict[str, Any]) -> RespuestasTest:
    """Quita lo que no son respuestas del test: claves de la tabla, `idUsuario` y la fecha."""
    respuestas: dict[str, Any] = {
        k: guardado[k] for k in ("ritmo", "dedicacion", "vivienda", "horasSolo", "aceptaNecesidades", "experiencia")
    }
    if guardado.get("comentario"):
        respuestas["comentario"] = guardado["comentario"]
    return respuestas  # type: ignore[return-value]


def _respuesta_error(error: ApiError) -> JSONResponse:
    return JSONResponse(error.cuerpo(), status_code=error.status)


def crear_app(deps: AppDeps) -> FastAPI:
    log = deps.logger or crear_logger("recommendation")
    # Sin documentación automática: el servicio solo expone las rutas del contrato.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    @app.middleware("http")
    async def base(request: Request, call_next):
        # Identidad solo del contexto del autorizador y comprobación de `Origin` (CSRF), antes de enrutar.
        request.state.identidad = leer_identidad(request.scope.get("aws.event"))
        if not origen_permitido(request.method, request.headers.get("origin"), request.headers.get("cookie")):
            return _respuesta_error(sin_permiso("Origen no permitido."))
        try:
            return await call_next(request)
        except ApiError as error:
            return _respuesta_error(error)
        except Exception as error:
            log.error("error no controlado", {"error": f"Error: {error}", "stack": traceback.format_exc()})
            return _respuesta_error(error_interno())

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, error: ApiError):
        return _respuesta_error(error)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, _error: StarletteHTTPException):
        # Ruta o método inexistente: 404 con el contrato de errores (nunca 405).
        return _respuesta_error(no_encontrado())

    def identidad_de(request: Request) -> Identidad | None:
        return request.state.identidad

    def adoptante(request: Request) -> Identidad:
        # Solo adoptantes (MIEMBRO, RESCATISTA, ADMINISTRADOR); el refugio recibe 403 (RN-42).
        return exigir_adoptante(identidad_de(request))

    def id_persona_de(ident: Identidad) -> str:
        # La clave del test es el `idPersona` de la identidad; un adoptante sin perfil no puede tener test.
        if not ident["idPersona"]:
            raise sin_permiso()
        return ident["idPersona"]

    async def leer_json(request: Request) -> Any:
        try:
            return json.loads(await request.body())
        except ValueError as error:
            raise validacion("El cuerpo de la petición debe ser JSON.") from error

    @app.get("/health")
    async def health():
        return {"service": "recommendation", "stage": deps.stage or "unknown", "status": "ok"}

    # Solo el propio test: la ruta no recibe ningún identificador (RN-41).
    @app.get("/test")
    async def obtener_test(request: Request):
        ident = adoptante(request)
        guardado = await asyncio.to_thread(deps.almacen.obtener, id_persona_de(ident))
        if not guardado:
            raise no_encontrado("Aún no has realizado el test.")
        return _solo_respuestas(guardado)

    @app.put("/test")
    async def guardar_test(request: Request):
        ident = adoptante(request)
        id_persona = id_persona_de(ident)
        respuestas, detalles, mensaje = validar_test(await leer_json(request))
        if respuestas is None:
            raise validacion(mensaje, detalles)
        # Reemplaza el test anterior (RN-40). Las respuestas se guardan tal cual, sin perfil calculado (RN-39).
        guardado: TestGuardado = {**respuestas, "idUsuario": ident["idUsuario"], "actualizadoEn": fecha_iso()}  # type: ignore[typeddict-item]
        await asyncio.to_thread(deps.almacen.guardar, id_persona, guardado)
        return Response(status_code=204)

    @app.delete("/test")
    async def eliminar_test(request: Request):
        ident = adoptante(request)
        await asyncio.to_thread(deps.almacen.eliminar, id_persona_de(ident))  # definitivo (RN-53)
        return Response(status_code=204)

    @app.get("/recommendations")
    async def recomendaciones(request: Request):
        ident = adoptante(request)
        guardado = await asyncio.to_thread(deps.almacen.obtener, id_persona_de(ident))
        if not guardado:
            raise no_encontrado("Realiza el test para recibir recomendaciones.")
        contexto = request.scope.get("aws.context")
        tiempo = getattr(contexto, "get_remaining_time_in_millis", None)
        tope = deps.tope_ia_mes or TOPE_IA_MES_POR_OMISION

        async def reservar() -> bool:
            mes = datetime.now(UTC).strftime("%Y-%m")
            return await asyncio.to_thread(deps.almacen.reservar_llamada_ia, mes, tope)

        resultado = await generar_recomendaciones(
            replace(
                deps.recomendar,
                tiempo_restante_ms=tiempo or deps.recomendar.tiempo_restante_ms,
                reservar_llamada=reservar if deps.recomendar.ia else None,
            ),
            _solo_respuestas(guardado),
            exigir_identidad(ident)["idUsuario"],
        )
        return resultado

    return app
