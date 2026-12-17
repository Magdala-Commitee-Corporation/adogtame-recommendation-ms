import json

import pytest

from recomendacion.consumidor import crear_consumidor_eventos
from recomendacion.eventos import manejadores_de_eventos
from tests.helpers import ID_PERSONA, ID_USUARIO, AlmacenMemoria, miembro, respuestas_validas

ID_EVENTO = "00000000-0000-4000-8000-0000000000e1"


def evento(tipo, datos, fecha="2026-12-15T12:00:00.000Z"):
    """Entrega por SQS: el cuerpo es el evento sin envoltorio."""
    cuerpo = {"idEvento": ID_EVENTO, "tipo": tipo, "fecha": fecha, "datos": datos}
    return {"Records": [{"messageId": "m1", "body": json.dumps(cuerpo)}]}


def guardar(almacen, id_persona, id_usuario, actualizado_en):
    almacen.guardar(id_persona, {**respuestas_validas(), "idUsuario": id_usuario, "actualizadoEn": actualizado_en})


def datos(id_usuario, fecha_cambio="2026-12-15T12:00:00.000Z"):
    return {"idUsuario": id_usuario, "fechaCambio": fecha_cambio}


@pytest.fixture
def preparado():
    almacen = AlmacenMemoria()
    return almacen, crear_consumidor_eventos("recommendation", manejadores_de_eventos(almacen))


class TestCuentaEliminada:
    def test_borra_el_test_de_esa_cuenta_buscandolo_por_id_usuario_sin_tocar_el_de_otras(self, preparado):
        almacen, handler = preparado
        guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-01T00:00:00.000Z")
        guardar(almacen, miembro(2)["idPersona"], miembro(2)["idUsuario"], "2026-12-01T00:00:00.000Z")
        r = handler(evento("CuentaEliminada", datos(ID_USUARIO)), None)
        assert r == {"batchItemFailures": []}
        assert list(almacen.items) == [miembro(2)["idPersona"]]

    def test_es_idempotente_repetir_el_evento_o_una_cuenta_sin_test_no_falla(self, preparado):
        almacen, handler = preparado
        guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-01T00:00:00.000Z")
        for _ in range(2):
            assert handler(evento("CuentaEliminada", datos(ID_USUARIO)), None)["batchItemFailures"] == []
        assert handler(evento("CuentaEliminada", datos(miembro(9)["idUsuario"])), None)["batchItemFailures"] == []

    def test_un_test_guardado_despues_del_cambio_no_se_borra_con_un_evento_tardio(self, preparado):
        almacen, handler = preparado
        guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-20T00:00:00.000Z")
        handler(
            evento("CuentaEliminada", datos(ID_USUARIO, "2026-12-10T00:00:00.000Z"), "2026-12-10T00:00:00.000Z"), None
        )
        assert len(almacen.items) == 1

    def test_ignora_cuenta_restaurada_el_test_no_se_recupera(self, preparado):
        _, handler = preparado
        assert handler(evento("CuentaRestaurada", datos(ID_USUARIO)), None) == {"batchItemFailures": []}

    def test_un_fallo_del_almacen_devuelve_el_mensaje_a_la_cola_para_reintentar(self):
        class Roto(AlmacenMemoria):
            def eliminar_por_usuario(self, *_):
                raise RuntimeError("DynamoDB")

        handler = crear_consumidor_eventos("recommendation", manejadores_de_eventos(Roto()))
        r = handler(evento("CuentaEliminada", datos(ID_USUARIO)), None)
        assert r == {"batchItemFailures": [{"itemIdentifier": "m1"}]}


class TestEntregaDirectaDeSns:
    def sns(self, tipo, datos_, mensajes=1):
        cuerpo = {"idEvento": ID_EVENTO, "tipo": tipo, "fecha": "2026-12-15T12:00:00.000Z", "datos": datos_}
        registro = {
            "EventSource": "aws:sns",
            "Sns": {
                "MessageId": "s1",
                "Message": json.dumps(cuerpo),
                "MessageAttributes": {"tipo": {"Type": "String", "Value": tipo}},
            },
        }
        return {"Records": [registro] * mensajes}

    def test_aplica_el_evento_y_no_devuelve_nada(self, preparado):
        almacen, handler = preparado
        guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-01T00:00:00.000Z")
        assert handler(self.sns("CuentaEliminada", datos(ID_USUARIO)), None) is None
        assert almacen.items == {}

    def test_si_falla_lanza_el_error_para_que_lambda_reintente(self):
        class Roto(AlmacenMemoria):
            def eliminar_por_usuario(self, *_):
                raise RuntimeError("DynamoDB")

        handler = crear_consumidor_eventos("recommendation", manejadores_de_eventos(Roto()))
        with pytest.raises(RuntimeError, match="DynamoDB"):
            handler(self.sns("CuentaEliminada", datos(ID_USUARIO)), None)


class TestFormatoDelEvento:
    def procesar(self, handler, cuerpo, message_id="m1"):
        return handler({"Records": [{"messageId": message_id, "body": cuerpo}]}, None)

    def test_un_evento_con_formato_invalido_se_descarta_sin_reintentar(self, preparado):
        almacen, handler = preparado
        guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-01T00:00:00.000Z")
        invalidos = [
            {
                "idEvento": "no-uuid",
                "tipo": "CuentaEliminada",
                "fecha": "2026-12-15T12:00:00Z",
                "datos": datos(ID_USUARIO),
            },
            {"idEvento": ID_EVENTO, "tipo": "CuentaEliminada", "fecha": "ayer", "datos": datos(ID_USUARIO)},
            {
                "idEvento": ID_EVENTO,
                "tipo": "CuentaEliminada",
                "fecha": "2026-12-15T12:00:00Z",
                "datos": {"idUsuario": "x"},
            },
            {"idEvento": ID_EVENTO, "tipo": "CuentaEliminada", "fecha": "2026-12-15T12:00:00Z", "datos": None},
            {
                "idEvento": ID_EVENTO,
                "tipo": "CuentaEliminada",
                "fecha": "2026-13-45T12:00:00Z",
                "datos": datos(ID_USUARIO),
            },
        ]
        for e in invalidos:
            assert self.procesar(handler, json.dumps(e)) == {"batchItemFailures": []}
        assert len(almacen.items) == 1

    def test_tipos_sin_manejador_o_sin_tipo_se_ignoran(self, preparado):
        _, handler = preparado
        assert self.procesar(handler, json.dumps({"tipo": "PerroAdoptado"})) == {"batchItemFailures": []}
        assert self.procesar(handler, json.dumps([1, 2])) == {"batchItemFailures": []}

    def test_el_tipo_puede_venir_solo_en_el_atributo_del_mensaje(self, preparado):
        almacen, handler = preparado
        guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-01T00:00:00.000Z")
        cuerpo = {"idEvento": ID_EVENTO, "fecha": "2026-12-15T12:00:00Z", "datos": datos(ID_USUARIO)}
        sobre = {"Message": json.dumps(cuerpo), "MessageAttributes": {"tipo": {"Value": "CuentaEliminada"}}}
        # Sin `tipo` en el cuerpo el evento no cumple el esquema: se descarta sin borrar nada.
        assert self.procesar(handler, json.dumps(sobre)) == {"batchItemFailures": []}
        assert len(almacen.items) == 1

    def test_un_cuerpo_que_no_es_json_cuenta_como_fallo(self, preparado):
        _, handler = preparado
        assert self.procesar(handler, "no es json") == {"batchItemFailures": [{"itemIdentifier": "m1"}]}

    def test_dentro_de_un_lote_se_aplican_por_fecha_del_evento(self):
        orden = []
        handler = crear_consumidor_eventos("recommendation", {"CuentaEliminada": lambda e: orden.append(e["fecha"])})

        def registro(id_, fecha):
            cuerpo = {"idEvento": ID_EVENTO, "tipo": "CuentaEliminada", "fecha": fecha, "datos": datos(ID_USUARIO)}
            return {"messageId": id_, "body": json.dumps(cuerpo)}

        handler({"Records": [registro("b", "2026-12-16T00:00:00Z"), registro("a", "2026-12-15T00:00:00Z")]}, None)
        assert orden == ["2026-12-15T00:00:00Z", "2026-12-16T00:00:00Z"]
