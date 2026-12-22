"""Almacén de DynamoDB contra una tabla simulada (la verificación real está en `integracion/`)."""

from decimal import Decimal

import pytest
from botocore.exceptions import ClientError

from recomendacion.almacen import AlmacenDynamo, clave_test
from tests.helpers import respuestas_validas


def error_cliente(codigo):
    return ClientError({"Error": {"Code": codigo, "Message": codigo}}, "Operacion")


class TablaFalsa:
    """Lo mínimo de `boto3.Table` que usa el almacén; registra las llamadas."""

    def __init__(self):
        self.llamadas = []
        self.item = None
        self.items = []
        self.falla = None

    def _llamar(self, nombre, **kw):
        self.llamadas.append((nombre, kw))
        if self.falla:
            raise self.falla
        return {}

    def get_item(self, **kw):
        self._llamar("get_item", **kw)
        return {"Item": self.item} if self.item else {}

    def put_item(self, **kw):
        return self._llamar("put_item", **kw)

    def delete_item(self, **kw):
        return self._llamar("delete_item", **kw)

    def update_item(self, **kw):
        return self._llamar("update_item", **kw)

    def query(self, **kw):
        self._llamar("query", **kw)
        return {"Items": self.items}


class RecursoFalso:
    def __init__(self, tabla):
        self.tabla = tabla
        self.nombre = None

    def Table(self, nombre):
        self.nombre = nombre
        return self.tabla


@pytest.fixture
def tabla():
    return TablaFalsa()


@pytest.fixture
def almacen(tabla):
    return AlmacenDynamo("Tabla", RecursoFalso(tabla))


def guardado(id_usuario="u-1", actualizado_en="2026-12-01T00:00:00.000Z", **extra):
    return {**respuestas_validas(), "idUsuario": id_usuario, "actualizadoEn": actualizado_en, **extra}


def test_la_clave_es_persona_y_test():
    assert clave_test("p-1") == {"pk": "PERSONA#p-1", "sk": "TEST"}


def test_sin_recurso_explicito_usa_boto3(monkeypatch):
    usado = {}

    class Boto:
        @staticmethod
        def resource(servicio):
            usado["servicio"] = servicio
            return RecursoFalso(TablaFalsa())

    monkeypatch.setattr("recomendacion.almacen.boto3", Boto)
    AlmacenDynamo("T")
    assert usado == {"servicio": "dynamodb"}


class TestTest:
    def test_obtener_lee_con_consistencia_y_convierte_los_decimales(self, almacen, tabla):
        tabla.item = {**clave_test("p-1"), **guardado(), "ritmo": Decimal("1"), "peso": Decimal("1.5")}
        r = almacen.obtener("p-1")
        assert r["ritmo"] == 1 and isinstance(r["ritmo"], int)
        assert r["peso"] == 1.5
        assert tabla.llamadas[0] == ("get_item", {"Key": clave_test("p-1"), "ConsistentRead": True})

    def test_obtener_sin_test_devuelve_none(self, almacen):
        assert almacen.obtener("nadie") is None

    def test_guardar_escribe_las_claves_y_omite_los_valores_none(self, almacen, tabla):
        almacen.guardar("p-1", guardado(comentario=None))
        (_, kw) = tabla.llamadas[0]
        assert kw["Item"] == {**clave_test("p-1"), **guardado()}
        assert "comentario" not in kw["Item"]

    def test_eliminar(self, almacen, tabla):
        almacen.eliminar("p-1")
        assert tabla.llamadas == [("delete_item", {"Key": clave_test("p-1")})]


class TestEliminarPorUsuario:
    cambio = "2026-12-10T00:00:00.000Z"

    def item(self, pk="PERSONA#p-1", sk="TEST", actualizado_en="2026-12-01T00:00:00.000Z"):
        return {"pk": pk, "sk": sk, "idUsuario": "u-1", "actualizadoEn": actualizado_en}

    def test_borra_con_condicion_sobre_la_fecha_leida(self, almacen, tabla):
        tabla.items = [self.item()]
        assert almacen.eliminar_por_usuario("u-1", self.cambio) == 1
        consulta, borrado = tabla.llamadas
        assert consulta[1]["IndexName"] == "PorUsuario"
        assert consulta[1]["ExpressionAttributeValues"] == {":u": "u-1"}
        assert borrado[1] == {
            "Key": {"pk": "PERSONA#p-1", "sk": "TEST"},
            "ConditionExpression": "actualizadoEn = :a",
            "ExpressionAttributeValues": {":a": "2026-12-01T00:00:00.000Z"},
        }

    def test_conserva_un_test_guardado_despues_del_cambio_y_lo_que_no_es_un_test(self, almacen, tabla):
        tabla.items = [self.item(actualizado_en="2026-12-20T00:00:00.000Z"), self.item(sk="OTRO")]
        assert almacen.eliminar_por_usuario("u-1", self.cambio) == 0
        assert [n for n, _ in tabla.llamadas] == ["query"]

    def test_conserva_un_test_reemplazado_entre_la_consulta_y_el_borrado(self, almacen, tabla):
        tabla.items = [self.item()]
        original = tabla.query

        def query_y_carrera(**kw):
            r = original(**kw)
            tabla.falla = error_cliente("ConditionalCheckFailedException")
            return r

        tabla.query = query_y_carrera
        assert almacen.eliminar_por_usuario("u-1", self.cambio) == 0

    def test_otros_errores_se_propagan(self, almacen, tabla):
        tabla.items = [self.item()]
        original = tabla.query

        def query_y_falla(**kw):
            r = original(**kw)
            tabla.falla = error_cliente("ProvisionedThroughputExceededException")
            return r

        tabla.query = query_y_falla
        with pytest.raises(ClientError):
            almacen.eliminar_por_usuario("u-1", self.cambio)


class TestCuota:
    def test_reserva_con_condicion_de_tope(self, almacen, tabla):
        assert almacen.reservar_llamada_ia("2026-12", 1500) is True
        assert tabla.llamadas[0] == (
            "update_item",
            {
                "Key": {"pk": "CUOTA#2026-12", "sk": "IA"},
                "UpdateExpression": "ADD llamadas :uno",
                "ConditionExpression": "attribute_not_exists(llamadas) OR llamadas < :tope",
                "ExpressionAttributeValues": {":uno": 1, ":tope": 1500},
            },
        )

    def test_al_alcanzar_el_tope_devuelve_false(self, almacen, tabla):
        tabla.falla = error_cliente("ConditionalCheckFailedException")
        assert almacen.reservar_llamada_ia("2026-12", 2) is False

    def test_otros_errores_se_propagan(self, almacen, tabla):
        tabla.falla = error_cliente("InternalServerError")
        with pytest.raises(ClientError):
            almacen.reservar_llamada_ia("2026-12", 2)

    def test_un_tope_no_entero_se_envia_como_decimal(self, almacen, tabla):
        almacen.reservar_llamada_ia("2026-12", 1.5)
        assert tabla.llamadas[0][1]["ExpressionAttributeValues"][":tope"] == Decimal("1.5")
