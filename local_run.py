"""
Recommendation en local, sin AWS: almacén real (`AlmacenDynamo`) sobre DynamoDB Local (docker compose up -d).
  uv run python local_run.py               aislado: perros de ejemplo (API client)
  uv run python local_run.py --conectado   con los otros tres servicios encendidos y la sesión real (web local)
Sin GEMINI_API_KEY responde con las plantillas de respaldo;
con ella llama a la IA real.
Aislado, la sesión se simula con `x-demo-usuario: ana | luis | refugio`; sin la cabecera, visitante.
"""

import asyncio
import json
import os
import re
import sys
import time
import traceback
import urllib.request
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import boto3
import uvicorn
from botocore.config import Config
from botocore.exceptions import ClientError
from tests.helpers import miembro, perro, refugio

from recomendacion.almacen import AlmacenDynamo
from recomendacion.app import AppDeps, crear_app
from recomendacion.consumidor import crear_consumidor_eventos
from recomendacion.eventos import manejadores_de_eventos
from recomendacion.ia import crear_gemini
from recomendacion.identidad import contexto_de_identidad
from recomendacion.interno import ClienteInterno
from recomendacion.recomendar import DepsRecomendar

PUERTO = int(os.environ.get("PORT", "3004"))
TABLA = "recommendation-local"
USUARIOS = {"ana": miembro(1), "luis": miembro(2), "refugio": refugio}

# Cliente fijo a la base local, con credenciales falsas: nunca llega a AWS aunque haya un perfil configurado.
ENDPOINT = os.environ.get("DYNAMODB_LOCAL", "http://localhost:8000")
if urlparse(ENDPOINT).hostname not in ("localhost", "127.0.0.1"):
    raise SystemExit(f"Solo se admite una base local: {ENDPOINT}")
DYNAMO = boto3.resource(
    "dynamodb",
    endpoint_url=ENDPOINT,
    region_name="us-east-1",
    aws_access_key_id="local",
    aws_secret_access_key="local",
    config=Config(retries={"max_attempts": 1}),
)


def preparar_tabla() -> None:
    """Espera al contenedor y crea la tabla si no existe. Repite la de `sst.config.ts`: si cambia allí, cambia aquí."""
    for intento in range(1, 16):
        try:
            DYNAMO.meta.client.list_tables()
            break
        except Exception as error:
            if intento == 15:
                raise SystemExit(f"DynamoDB Local no responde en {ENDPOINT}. Ejecuta: docker compose up -d") from error
            time.sleep(1)
    try:
        DYNAMO.create_table(
            TableName=TABLA,
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": a, "AttributeType": "S"} for a in ("pk", "sk", "idUsuario")],
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "PorUsuario",
                    "KeySchema": [{"AttributeName": "idUsuario", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        )
        DYNAMO.meta.client.get_waiter("table_exists").wait(
            TableName=TABLA, WaiterConfig={"Delay": 1, "MaxAttempts": 30}
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceInUseException":
            raise  # si ya existía, se conservan sus datos


def hace(dias: int) -> str:
    """Fecha de hace `dias` días (AAAA-MM-DD), para que las edades no envejezcan."""
    return (datetime.now(UTC) - timedelta(days=dias)).date().isoformat()


def publicado(dias: int) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).isoformat().replace("+00:00", "Z")


def perros_de_ejemplo() -> list[dict]:
    return [
        perro(
            nombre="Luna",
            tamano="pequeno",
            pelaje="corto",
            fechaNacimiento=hace(1500),
            fechaPublicacion=publicado(200),
            descripcion="Tranquila, convive con gatos.",
        ),
        perro(
            nombre="Rocky",
            tamano="grande",
            fechaNacimiento=hace(600),
            fechaPublicacion=publicado(30),
            descripcion="Muy activo, le encanta correr.",
        ),
        perro(
            nombre="Nube", tamano="pequeno", pelaje="largo", fechaNacimiento=hace(120), fechaPublicacion=publicado(10)
        ),
        perro(
            nombre="Toby", fechaNacimiento=hace(3600), fechaPublicacion=publicado(300), descripcion="Senior cariñoso."
        ),
        perro(nombre="Kira", fechaNacimiento=hace(800), fechaPublicacion=publicado(60), vacunasAlDia=False),
        perro(
            nombre="Max", tamano="grande", pelaje="largo", fechaNacimiento=hace(1800), fechaPublicacion=publicado(90)
        ),
        perro(
            nombre="Canela",
            fechaNacimiento=hace(1200),
            fechaPublicacion=publicado(5),
            necesidadesEspeciales="Medicación diaria",
        ),
        perro(nombre="Simba", tamano="pequeno", fechaNacimiento=hace(500), fechaPublicacion=publicado(45)),
    ]


# ---------- Conexión con los demás `local-run` (solo con --conectado) ----------

CONECTADO = "--conectado" in sys.argv[1:]
PUERTOS = {"auth": 3001, "dogs": 3002, "requests": 3003, "recommendation": 3004}


def _enviar(servicio: str, ruta: str, cuerpo: dict, timeout_s: float = 25) -> dict:
    peticion = urllib.request.Request(
        f"http://127.0.0.1:{PUERTOS[servicio]}{ruta}",
        data=json.dumps(cuerpo).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(peticion, timeout=timeout_s) as r:  # lanza HTTPError si no es 2xx
        return json.loads(r.read())


def cliente_de(servicio: str) -> ClienteInterno:
    """El mismo cliente interno de producción; solo cambia la invocación de Lambda por HTTP local."""
    return ClienteInterno(
        servicio,
        "recommendation",
        funcion=lambda s: s,
        invocar=lambda funcion, carga: _enviar(funcion, "/_local/interno", carga),
    )


COOKIE = re.compile(r"(?:^|;\s*)adog_sesion=([^;]+)")


def identidad_de(cabeceras: dict[str, str]) -> dict | None:
    """Con --conectado, la sesión real: la cookie se valida en Auth, como hace el autorizador."""
    if not CONECTADO:
        return USUARIOS.get(cabeceras.get("x-demo-usuario", ""))
    token = COOKIE.search(cabeceras.get("cookie", ""))
    return cliente_de("auth").llamar("validarSesion", {"token": token[1]})["identidad"] if token else None


# ---------- Servicio ----------


def crear_servicio():
    almacen = AlmacenDynamo(TABLA, DYNAMO)
    perros = perros_de_ejemplo()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    dogs = cliente_de("dogs")

    async def candidatos(args: dict) -> list[dict]:
        # Las exclusiones del test también las aplica el servicio (`preseleccionar`).
        return (await asyncio.to_thread(dogs.llamar, "candidatos", args))["perros"] if CONECTADO else perros

    app = crear_app(
        AppDeps(
            almacen=almacen,
            stage="local",
            recomendar=DepsRecomendar(
                candidatos=candidatos,
                ia=crear_gemini(api_key, os.environ.get("GEMINI_MODEL") or None) if api_key else None,
                log=lambda evento, datos=None: print("AVISO", evento, datos or ""),
            ),
        )
    )
    consumidor = crear_consumidor_eventos("recommendation", manejadores_de_eventos(almacen))

    def recibir(cuerpo: str) -> dict:
        """Aplica un evento con el consumidor real; si falla lanza, y quien lo publicó lo avisa."""
        r = consumidor({"Records": [{"messageId": "local", "body": cuerpo}]})
        if r and r["batchItemFailures"]:
            raise RuntimeError("falló el evento")
        return {}

    return app, recibir


async def _leer_cuerpo(receive) -> bytes:
    trozos = []
    while True:
        mensaje = await receive()
        trozos.append(mensaje.get("body", b""))
        if not mensaje.get("more_body"):
            return b"".join(trozos)


def crear_asgi(app, recibir):
    """Lo que en AWS hacen API Gateway (identidad del autorizador) y la función `Events`."""

    async def asgi(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        metodo, ruta = (
            scope["method"],
            scope["path"] + (f"?{scope['query_string'].decode()}" if scope["query_string"] else ""),
        )
        cabeceras = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        estado = 0

        async def enviar(mensaje):
            nonlocal estado
            if mensaje["type"] == "http.response.start":
                estado = mensaje["status"]
            await send(mensaje)

        async def responder(codigo: int, datos: dict):
            await enviar(
                {"type": "http.response.start", "status": codigo, "headers": [(b"content-type", b"application/json")]}
            )
            await enviar({"type": "http.response.body", "body": json.dumps(datos).encode()})

        try:
            # Lo que en AWS es la función `Events`.
            if CONECTADO and scope["path"] == "/_local/eventos":
                cuerpo = await _leer_cuerpo(receive)
                await responder(200, await asyncio.to_thread(recibir, cuerpo.decode()))
            else:
                identidad = await asyncio.to_thread(identidad_de, cabeceras)
                evento = {"requestContext": {"authorizer": {"lambda": contexto_de_identidad(identidad)}}}
                await app({**scope, "aws.event": evento}, receive, enviar)
            print(f"{metodo} {ruta} -> {estado}", flush=True)
        except Exception:
            print(f"{metodo} {ruta} -> 502", traceback.format_exc(), flush=True)
            await responder(
                502,
                {
                    "codigo": "DEPENDENCIA_NO_DISPONIBLE",
                    "mensaje": "Un servicio local no responde. Revisa que los cuatro estén encendidos.",
                },
            )

    return asgi


class Servidor(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        print(f"Listo en http://localhost:{PUERTO}{' (conectado)' if CONECTADO else ''}", flush=True)


if __name__ == "__main__":
    preparar_tabla()
    asgi = crear_asgi(*crear_servicio())
    config = uvicorn.Config(asgi, host="127.0.0.1", port=PUERTO, log_level="warning", access_log=False, lifespan="off")
    asyncio.run(Servidor(config).serve())
