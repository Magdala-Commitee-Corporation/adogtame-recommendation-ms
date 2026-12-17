"""
Cliente de las operaciones internas de otro servicio (Lambda `Internal`, adog_MS.md §2.4).

Payload `{ op, args, caller, requestId }`; respuesta `{ ok: true, data }` o `{ ok: false, error: { codigo, mensaje } }`.
Reintenta una sola vez, y solo las operaciones de lectura.
"""

import json
import os
import uuid
from collections.abc import Callable, Mapping
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ConnectTimeoutError, ReadTimeoutError

from recomendacion.errores import ApiError, dependencia_no_disponible, estado_de_codigo
from recomendacion.registro import Logger, crear_logger

TIMEOUT_POR_OMISION_S = 25
# Operaciones de lectura de `Dogs` que usa este servicio (contrato `lectura: true`).
OPERACIONES_DE_LECTURA = {"dogs": {"consultarPerros", "candidatos", "listarPerrosDePublicador"}}

Invocar = Callable[[str, dict[str, Any]], Any]


def _invocar_lambda(timeout_s: float) -> Invocar:
    cliente = boto3.client(
        "lambda",
        config=Config(read_timeout=timeout_s, connect_timeout=timeout_s, retries={"max_attempts": 1}),
    )

    def invocar(funcion: str, carga: dict[str, Any]) -> Any:
        r = cliente.invoke(FunctionName=funcion, InvocationType="RequestResponse", Payload=json.dumps(carga))
        if r.get("FunctionError"):
            raise ApiError(502, "DEPENDENCIA_NO_DISPONIBLE", "El servicio interno falló.")
        return json.loads(r["Payload"].read().decode("utf-8"))

    return invocar


class ClienteInterno:
    def __init__(
        self,
        servicio: str,
        llamante: str,
        *,
        invocar: Invocar | None = None,
        funcion: Callable[[str], str | None] | None = None,
        logger: Logger | None = None,
        timeout_s: float = TIMEOUT_POR_OMISION_S,
        entorno: Mapping[str, str] | None = None,
    ):
        self.servicio = servicio
        self.llamante = llamante
        self.logger = logger or crear_logger(llamante)
        self.timeout_s = timeout_s
        self._invocar = invocar
        entorno = os.environ if entorno is None else entorno
        self._funcion = funcion or (lambda s: entorno.get(f"INTERNAL_FN_{s.upper()}"))

    def _invocador(self) -> Invocar:
        if self._invocar is None:
            self._invocar = _invocar_lambda(self.timeout_s)
        return self._invocar

    def _intento(self, funcion: str, carga: dict[str, Any]) -> Any:
        try:
            return self._invocador()(funcion, carga)
        except ApiError:
            raise
        except Exception as error:
            agotado = isinstance(error, TimeoutError | ReadTimeoutError | ConnectTimeoutError)
            self.logger.warn(
                "llamada interna fallida",
                {
                    "servicio": self.servicio,
                    "op": carga["op"],
                    "requestId": carga["requestId"],
                    "agotado": agotado,
                    "error": f"{type(error).__name__}: {error}",
                },
            )
            raise dependencia_no_disponible(504 if agotado else 502) from error

    def llamar(self, op: str, args: dict[str, Any], request_id: str | None = None) -> Any:
        funcion = self._funcion(self.servicio)
        if not funcion:
            raise dependencia_no_disponible(503, f'No hay función interna configurada para "{self.servicio}".')
        carga = {"op": op, "args": args, "caller": self.llamante, "requestId": request_id or str(uuid.uuid4())}
        lectura = op in OPERACIONES_DE_LECTURA.get(self.servicio, set())
        try:
            respuesta = self._intento(funcion, carga)
        except ApiError:
            if not lectura:
                raise
            respuesta = self._intento(funcion, carga)  # un solo reintento, solo en lecturas
        if not respuesta.get("ok"):
            error = respuesta["error"]
            raise ApiError(estado_de_codigo(error["codigo"]), error["codigo"], error["mensaje"], error.get("detalles"))
        return respuesta["data"]
