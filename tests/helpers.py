"""Ayudas de prueba: identidades, perros y test de ejemplo, almacén en memoria, IA falsa y la app lista para llamar."""

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from recomendacion.app import AppDeps, crear_app
from recomendacion.identidad import contexto_de_identidad
from recomendacion.recomendar import DepsRecomendar

AHORA = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)


def uuid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


ID_USUARIO = uuid(1)
ID_PERSONA = uuid(2)


def miembro(n: int = 1) -> dict:
    return {"idUsuario": uuid(n * 10), "rol": "MIEMBRO", "idPersona": uuid(n * 10 + 1), "idRefugio": None}


yo = {"idUsuario": ID_USUARIO, "rol": "MIEMBRO", "idPersona": ID_PERSONA, "idRefugio": None}
admin = {"idUsuario": uuid(99), "rol": "ADMINISTRADOR", "idPersona": uuid(98), "idRefugio": None}
refugio = {"idUsuario": uuid(50), "rol": "REFUGIO", "idPersona": None, "idRefugio": uuid(51)}


def respuestas_validas(**extra: Any) -> dict:
    return {
        "ritmo": 0,
        "dedicacion": 0,
        "vivienda": "casa_con_patio",
        "horasSolo": "entre_4_8",
        "aceptaNecesidades": True,
        "experiencia": 0,
        **extra,
    }


_contador = [100]


def perro(**extra: Any) -> dict:
    """Perro con valores neutros (adulto mediano de pelaje mediano, al día, publicado hoy)."""
    n = _contador[0]
    _contador[0] += 1
    return {
        "idPerro": uuid(n),
        "nombre": f"Perro{n}",
        "fechaNacimiento": "2022-12-15",  # 4 años: adulto
        "tamano": "mediano",
        "pesoKg": 15,
        "pelaje": "mediano",
        "sexo": "macho",
        "razaNombre": "Mestizo",
        "colorNombre": "Café",
        "vacunasAlDia": True,
        "esterilizado": True,
        "caracteristicas": None,
        "necesidadesEspeciales": None,
        "fechaPublicacion": "2026-12-15T12:00:00Z",
        "fotoPrincipal": None,
        **extra,
    }


def _ms(fecha: str) -> float:
    return datetime.fromisoformat(fecha).timestamp()


class AlmacenMemoria:
    def __init__(self):
        self.items: dict[str, dict] = {}
        self.cuota: dict[str, int] = {}

    # Como DynamoDB: el elemento trae las claves de la tabla además de los datos.
    def obtener(self, id_persona):
        t = self.items.get(id_persona)
        return {"pk": f"PERSONA#{id_persona}", "sk": "TEST", **t} if t else None

    def guardar(self, id_persona, test):
        self.items[id_persona] = dict(test)

    def eliminar(self, id_persona):
        self.items.pop(id_persona, None)

    def eliminar_por_usuario(self, id_usuario, fecha_cambio):
        n = 0
        for k, v in list(self.items.items()):
            if v["idUsuario"] == id_usuario and _ms(v["actualizadoEn"]) <= _ms(fecha_cambio):
                del self.items[k]
                n += 1
        return n

    def reservar_llamada_ia(self, mes, tope):
        n = self.cuota.get(mes, 0)
        if n >= tope:
            return False
        self.cuota[mes] = n + 1
        return True


class IaFalsa:
    """IA falsa: registra las solicitudes y responde lo que se le programe."""

    def __init__(self, responder):
        self.responder = responder
        self.solicitudes: list[dict] = []
        self.plazos: list[int | None] = []

    async def recomendar(self, solicitud, timeout_ms=None):
        self.solicitudes.append(solicitud)
        self.plazos.append(timeout_ms)
        r = self.responder(solicitud)
        if asyncio.iscoroutine(r):
            r = await r
        return r


def respuesta_valida(s: dict, n: int | None = None) -> dict:
    """Respuesta válida: los primeros `n` candidatos, con textos de la IA."""
    n = min(6, len(s["candidatos"])) if n is None else n
    return {
        "perros": [
            {
                "id": c["id"],
                "por_que": f"IA: {c['nombre']} encaja",
                "lo_que_debes_saber": f"IA: {c['nombre']} pide paciencia",
            }
            for c in s["candidatos"][:n]
        ]
    }


class ConIdentidad:
    """Envoltorio ASGI que simula lo que entrega Mangum: el evento de API Gateway con el contexto del autorizador."""

    def __init__(self, app, ident, contexto=None):
        self.app, self.ident, self.contexto = app, ident, contexto

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            scope["aws.event"] = {
                "requestContext": {"requestId": "test", "authorizer": {"lambda": contexto_de_identidad(self.ident)}}
            }
            if self.contexto is not None:
                scope["aws.context"] = self.contexto
        await self.app(scope, receive, send)


@dataclass
class AppDePrueba:
    app: Any
    almacen: AlmacenMemoria
    llamadas_dogs: list

    @property
    def items(self):
        return self.almacen.items

    @property
    def cuota(self):
        return self.almacen.cuota

    def llamar(self, metodo: str, ruta: str, cuerpo: Any = None, ident: dict | None = yo, **kw):
        cliente = TestClient(ConIdentidad(self.app, ident), raise_server_exceptions=False)
        if cuerpo is not None:
            kw.setdefault("content", json.dumps(cuerpo))
            kw.setdefault("headers", {"content-type": "application/json"})
        return cliente.request(metodo, ruta, **kw)


def crear_app_de_prueba(
    perros=None, candidatos=None, ia=None, tiempo_restante_ms=None, tope_ia_mes=None
) -> AppDePrueba:
    almacen = AlmacenMemoria()
    llamadas_dogs: list = []

    async def por_omision(args):
        llamadas_dogs.append(args)
        return perros or []

    recomendar = DepsRecomendar(
        candidatos=candidatos or por_omision,
        ia=ia,
        tiempo_restante_ms=tiempo_restante_ms,
        ahora=lambda: AHORA,
    )
    app = crear_app(AppDeps(almacen=almacen, recomendar=recomendar, stage="test", tope_ia_mes=tope_ia_mes))
    return AppDePrueba(app, almacen, llamadas_dogs)


def n_perros_para_contexto(n: int) -> list[dict]:
    return [perro(nombre=f"P{i}") for i in range(n)]
