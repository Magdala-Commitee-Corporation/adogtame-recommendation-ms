"""
Acceso a datos del test. La implementación real es DynamoDB (verificada con el humo contra `dev` y con
DynamoDB Local); las pruebas usan la implementación en memoria de `tests/helpers.py`.
"""

from decimal import Decimal
from typing import Any, Protocol

import boto3
from botocore.exceptions import ClientError

from recomendacion.dominio import ms_de
from recomendacion.tipos import TestGuardado


class AlmacenTest(Protocol):
    def obtener(self, id_persona: str) -> TestGuardado | None: ...

    def guardar(self, id_persona: str, test: TestGuardado) -> None: ...

    def eliminar(self, id_persona: str) -> None:
        """Borrado definitivo (RN-53). Idempotente."""

    def eliminar_por_usuario(self, id_usuario: str, fecha_cambio: str) -> int:
        """
        `CuentaEliminada` solo trae `idUsuario`: se busca por el índice `PorUsuario` y se borra el test
        guardado hasta `fecha_cambio` (uno guardado después, tras restaurar la cuenta, se conserva).
        """
        ...

    def reservar_llamada_ia(self, mes: str, tope: float) -> bool:
        """Cuenta una llamada a la IA del mes; `False` si ya se alcanzó el tope (RNF-18)."""
        ...


def clave_test(id_persona: str) -> dict[str, str]:
    return {"pk": f"PERSONA#{id_persona}", "sk": "TEST"}


def _a_python(valor: Any) -> Any:
    """boto3 devuelve los números como `Decimal`; el resto del servicio usa `int` y `float`."""
    if isinstance(valor, Decimal):
        return int(valor) if valor == valor.to_integral_value() else float(valor)
    if isinstance(valor, dict):
        return {k: _a_python(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_a_python(v) for v in valor]
    return valor


def _numero(valor: float) -> int | Decimal:
    return int(valor) if float(valor).is_integer() else Decimal(str(valor))


def _condicion_fallida(error: ClientError) -> bool:
    return error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


class AlmacenDynamo:
    def __init__(self, tabla: str, recurso: Any = None):
        # Sin recurso explícito se usa la configuración de la Lambda (o `AWS_ENDPOINT_URL_DYNAMODB`).
        self.tabla = (recurso or boto3.resource("dynamodb")).Table(tabla)

    def obtener(self, id_persona: str) -> TestGuardado | None:
        r = self.tabla.get_item(Key=clave_test(id_persona), ConsistentRead=True)
        item = r.get("Item")
        return _a_python(item) if item else None

    def guardar(self, id_persona: str, test: TestGuardado) -> None:
        item = {**clave_test(id_persona), **{k: v for k, v in test.items() if v is not None}}
        self.tabla.put_item(Item=item)

    def eliminar(self, id_persona: str) -> None:
        self.tabla.delete_item(Key=clave_test(id_persona))

    def eliminar_por_usuario(self, id_usuario: str, fecha_cambio: str) -> int:
        r = self.tabla.query(
            IndexName="PorUsuario",
            KeyConditionExpression="idUsuario = :u",
            ExpressionAttributeValues={":u": id_usuario},
        )
        borrados = 0
        for item in r.get("Items", []):
            if item["sk"] != "TEST" or ms_de(item["actualizadoEn"]) > ms_de(fecha_cambio):
                continue
            try:
                self.tabla.delete_item(
                    Key={"pk": item["pk"], "sk": item["sk"]},
                    ConditionExpression="actualizadoEn = :a",
                    ExpressionAttributeValues={":a": item["actualizadoEn"]},
                )
                borrados += 1
            except ClientError as error:
                if not _condicion_fallida(error):
                    raise  # si no, lo reemplazaron entre tanto
        return borrados

    def reservar_llamada_ia(self, mes: str, tope: float) -> bool:
        try:
            self.tabla.update_item(
                Key={"pk": f"CUOTA#{mes}", "sk": "IA"},
                UpdateExpression="ADD llamadas :uno",
                ConditionExpression="attribute_not_exists(llamadas) OR llamadas < :tope",
                ExpressionAttributeValues={":uno": 1, ":tope": _numero(tope)},
            )
            return True
        except ClientError as error:
            if _condicion_fallida(error):
                return False
            raise
