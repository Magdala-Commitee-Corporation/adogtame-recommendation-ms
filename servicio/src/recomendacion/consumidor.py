"""
Consumidor de eventos de Lambda (adog_MS.md §2.4). Acepta los dos orígenes:

- SNS directo (`Records[].Sns`, suscripción de Lambda al tema): si algún registro falla, lanza el error
  después de procesar los demás para que Lambda reintente la invocación (asíncrona, 2 reintentos) y, agotados,
  la deje en la DLQ de fallos.
- SQS (`Records[].body`): devuelve `batchItemFailures`; solo el registro fallido vuelve a la cola.

Por cada registro: valida el evento con su esquema, ejecuta el manejador y registra el resultado. Los tipos
sin manejador se ignoran. Un evento con formato inválido se descarta (no se reintenta).
"""

import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from recomendacion.registro import Logger, crear_logger

_UUID = re.compile(
    r"^(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
    r"|00000000-0000-0000-0000-000000000000|ffffffff-ffff-ffff-ffff-ffffffffffff)$",
    re.IGNORECASE,
)
_FECHA_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):[0-5]\d:[0-5]\d(\.\d+)?(Z|[+-]([01]\d|2[0-3]):[0-5]\d)$")

Manejador = Callable[[dict[str, Any]], None]


def _es_uuid(valor: Any) -> bool:
    return isinstance(valor, str) and bool(_UUID.match(valor))


def _es_fecha_iso(valor: Any) -> bool:
    if not isinstance(valor, str) or not _FECHA_ISO.match(valor):
        return False
    try:
        datetime.fromisoformat(valor)
    except ValueError:
        return False
    return True


def _evento_valido(tipo: str, evento: Any) -> bool:
    """Sobre `{ idEvento, tipo, fecha, datos }` (contrato `eventosSchemas` de `@adogtame/shared`)."""
    if not isinstance(evento, dict) or not _es_uuid(evento.get("idEvento")) or evento.get("tipo") != tipo:
        return False
    if not _es_fecha_iso(evento.get("fecha")):
        return False
    datos = evento.get("datos")
    if tipo in ("CuentaEliminada", "CuentaRestaurada"):
        return isinstance(datos, dict) and _es_uuid(datos.get("idUsuario")) and _es_fecha_iso(datos.get("fechaCambio"))
    return False


def leer_evento(cuerpo: str) -> tuple[Any, str | None]:
    """Saca el evento de un registro (notificación de SNS o entrega sin envoltorio) y el atributo `tipo`."""
    raiz = json.loads(cuerpo)
    if isinstance(raiz, dict) and isinstance(raiz.get("Message"), str):
        atributo = ((raiz.get("MessageAttributes") or {}).get("tipo") or {}).get("Value")
        return json.loads(raiz["Message"]), atributo
    return raiz, None


def _fecha_de(cuerpo: str) -> float:
    try:
        evento, _ = leer_evento(cuerpo)
        return datetime.fromisoformat(evento.get("fecha", "")).timestamp()
    except Exception:
        return 0


def _cuerpo_de_sns(registro: dict[str, Any]) -> str:
    sns = registro["Sns"]
    atributos = {k: {"Value": v.get("Value")} for k, v in (sns.get("MessageAttributes") or {}).items()}
    return json.dumps({"Message": sns["Message"], "MessageAttributes": atributos})


def crear_consumidor_eventos(
    servicio: str, manejadores: dict[str, Manejador], logger: Logger | None = None
) -> Callable[[dict[str, Any], Any], dict[str, Any] | None]:
    logger = logger or crear_logger(servicio)

    def procesar(cuerpo: str, message_id: str) -> None:
        crudo, tipo_atributo = leer_evento(cuerpo)
        tipo = (crudo.get("tipo") if isinstance(crudo, dict) else None) or tipo_atributo
        manejador = manejadores.get(tipo) if tipo else None
        if not tipo or not manejador:
            logger.info("evento ignorado", {"tipo": tipo, "messageId": message_id})
            return
        if not _evento_valido(tipo, crudo):
            logger.error("evento con formato inválido, se descarta", {"tipo": tipo, "messageId": message_id})
            return
        manejador(crudo)
        logger.info("evento aplicado", {"tipo": tipo, "idEvento": crudo["idEvento"]})

    def procesar_todos(registros: list[tuple[str, str]]) -> tuple[list[str], Exception | None]:
        fallidos: list[str] = []
        primer_error: Exception | None = None
        # Por fecha del evento, para que dentro de un lote se apliquen en orden.
        for id_registro, cuerpo in sorted(registros, key=lambda r: _fecha_de(r[1])):
            try:
                procesar(cuerpo, id_registro)
            except Exception as error:
                logger.error(
                    "falló el procesamiento de un evento", {"messageId": id_registro, "error": f"Error: {error}"}
                )
                fallidos.append(id_registro)
                primer_error = primer_error or error
        return fallidos, primer_error

    def manejador(event: dict[str, Any], _context: Any = None) -> dict[str, Any] | None:
        registros = event.get("Records") or []
        if registros and "Sns" in registros[0]:
            fallidos, primer_error = procesar_todos([(r["Sns"]["MessageId"], _cuerpo_de_sns(r)) for r in registros])
            if fallidos and primer_error:
                raise primer_error
            return None
        fallidos, _ = procesar_todos([(r["messageId"], r["body"]) for r in registros])
        return {"batchItemFailures": [{"itemIdentifier": i} for i in fallidos]}

    return manejador
