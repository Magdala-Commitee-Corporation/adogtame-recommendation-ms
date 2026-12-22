"""Pruebas de integración: solo contra DynamoDB Local (`docker compose up -d`, ver `compose.yaml`)."""

import os
import time
from pathlib import Path
from urllib.parse import urlparse

import boto3
import pytest

from recomendacion.almacen import AlmacenDynamo

ARCHIVO_ENTORNO = Path(__file__).parents[2] / ".env.integration.testing"


def _cargar_entorno() -> None:
    if not ARCHIVO_ENTORNO.exists():
        return
    for linea in ARCHIVO_ENTORNO.read_text().splitlines():
        if linea.strip() and not linea.startswith("#") and "=" in linea:
            clave, _, valor = linea.partition("=")
            os.environ.setdefault(clave.strip(), valor.strip())
    # boto3 lee `AWS_DEFAULT_REGION` (en Lambda existen las dos).
    os.environ.setdefault("AWS_DEFAULT_REGION", os.environ.get("AWS_REGION", "us-east-1"))


@pytest.fixture(scope="session")
def tabla():
    """Crea una tabla igual a la de `sst.config.ts` (si cambia allí, hay que cambiarla aquí) y la borra al terminar."""
    _cargar_entorno()
    endpoint = os.environ.get("AWS_ENDPOINT_URL_DYNAMODB")
    # Se detiene antes de cualquier llamada si la base no es local.
    if not endpoint or urlparse(endpoint).hostname not in ("localhost", "127.0.0.1"):
        raise RuntimeError(
            f"Las pruebas de integración solo corren contra DynamoDB local; endpoint: {endpoint or 'sin definir'}"
        )
    nombre = f"recommendation-it-{int(time.time() * 1000)}"
    cliente = boto3.client("dynamodb", endpoint_url=endpoint)
    for intento in range(1, 31):  # el contenedor puede tardar unos segundos en aceptar peticiones
        try:
            cliente.list_tables()
            break
        except Exception:
            if intento == 30:
                raise
            time.sleep(1)
    cliente.create_table(
        TableName=nombre,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
            {"AttributeName": "idUsuario", "AttributeType": "S"},
        ],
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "PorUsuario",
                "KeySchema": [{"AttributeName": "idUsuario", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    )
    cliente.get_waiter("table_exists").wait(TableName=nombre)
    yield nombre
    cliente.delete_table(TableName=nombre)


@pytest.fixture(scope="session")
def almacen(tabla):
    # Sin recurso explícito: se prueba la misma configuración que usa la Lambda.
    return AlmacenDynamo(tabla)
