"""La app dentro de Mangum con eventos reales de API Gateway HTTP API (payload 2.0)."""

import json

from mangum import Mangum

from tests.helpers import crear_app_de_prueba, miembro, respuestas_validas


class Contexto:
    aws_request_id = "req-1"

    def get_remaining_time_in_millis(self):
        return 29_000


def evento(metodo, ruta, cuerpo=None, ident=None, cabeceras=None, cookies=None):
    ident = ident or miembro()
    contexto = {k: (v or "") for k, v in ident.items()}
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": ruta,
        "rawQueryString": "",
        "cookies": cookies or [],
        "headers": {"content-type": "application/json", **(cabeceras or {})},
        "requestContext": {
            "accountId": "1",
            "apiId": "api",
            "domainName": "recommendation-api.dev.adogtame.vieerr.xyz",
            "domainPrefix": "recommendation-api",
            "http": {"method": metodo, "path": ruta, "protocol": "HTTP/1.1", "sourceIp": "1.2.3.4", "userAgent": "t"},
            "requestId": "r1",
            "routeKey": "$default",
            "stage": "$default",
            "time": "15/Dec/2026:12:00:00 +0000",
            "timeEpoch": 1,
            "authorizer": {"lambda": contexto},
        },
        "body": json.dumps(cuerpo) if cuerpo is not None else None,
        "isBase64Encoded": False,
    }


def test_flujo_completo_con_la_identidad_del_autorizador():
    a = crear_app_de_prueba()
    handler = Mangum(a.app, lifespan="off")
    put = handler(evento("PUT", "/test", respuestas_validas(comentario="hola")), Contexto())
    assert put["statusCode"] == 204
    get = handler(evento("GET", "/test"), Contexto())
    assert get["statusCode"] == 200
    assert json.loads(get["body"]) == respuestas_validas(comentario="hola")
    assert get["headers"]["content-type"] == "application/json"
    assert list(a.items) == [miembro()["idPersona"]]


def test_un_visitante_sin_contexto_de_identidad_recibe_401():
    handler = Mangum(crear_app_de_prueba().app, lifespan="off")
    visitante = {"idUsuario": None, "rol": None, "idPersona": None, "idRefugio": None}
    r = handler(evento("GET", "/test", ident=visitante), Contexto())
    assert r["statusCode"] == 401
    assert json.loads(r["body"])["codigo"] == "NO_AUTENTICADO"


def test_la_cookie_de_sesion_sin_origin_se_rechaza_en_peticiones_que_cambian_datos():
    handler = Mangum(crear_app_de_prueba().app, lifespan="off")
    r = handler(evento("DELETE", "/test", cookies=["adog_sesion=abc"]), Contexto())
    assert r["statusCode"] == 403
    ok = handler(
        evento("DELETE", "/test", cookies=["adog_sesion=abc"], cabeceras={"origin": "https://dev.adogtame.vieerr.xyz"}),
        Contexto(),
    )
    assert ok["statusCode"] == 204


def test_usa_el_tiempo_restante_del_contexto_de_lambda():
    from tests.helpers import IaFalsa, perro, respuesta_valida

    ia = IaFalsa(respuesta_valida)
    a = crear_app_de_prueba(perros=[perro() for _ in range(3)], ia=ia)
    handler = Mangum(a.app, lifespan="off")
    handler(evento("PUT", "/test", respuestas_validas()), Contexto())
    r = handler(evento("GET", "/recommendations"), Contexto())
    assert json.loads(r["body"])["fuente"] == "ia"
    assert ia.plazos == [20_000]  # min(20 s, 29 s - 2 s)
