"""Integración del almacén real (`recomendacion.almacen`) con DynamoDB Local. Se pide con `pytest -m integracion`."""

import os

import boto3
import pytest

from recomendacion.almacen import AlmacenDynamo, clave_test
from tests.helpers import respuestas_validas

pytestmark = pytest.mark.integracion

CAMBIO = "2026-12-10T00:00:00.000Z"


def guardado(id_usuario, actualizado_en, **extra):
    return {**respuestas_validas(), "idUsuario": id_usuario, "actualizadoEn": actualizado_en, **extra}


class TestTestDelUsuario:
    def test_sin_test_devuelve_none(self, almacen):
        assert almacen.obtener("nadie") is None

    def test_guarda_y_lee_con_las_claves_de_la_tabla(self, almacen):
        t = guardado("u-1", "2026-12-01T00:00:00.000Z", comentario="tranquilo")
        almacen.guardar("p-1", t)
        assert almacen.obtener("p-1") == {**clave_test("p-1"), **t}

    def test_guardar_reemplaza_el_test_y_admite_un_comentario_none(self, almacen):
        almacen.guardar("p-2", guardado("u-2", "2026-12-01T00:00:00.000Z", comentario="antes"))
        almacen.guardar("p-2", guardado("u-2", "2026-12-02T00:00:00.000Z", comentario=None))
        leido = almacen.obtener("p-2")
        assert leido["actualizadoEn"] == "2026-12-02T00:00:00.000Z"
        assert "comentario" not in leido

    def test_los_numeros_vuelven_como_int(self, almacen):
        almacen.guardar("p-8", guardado("u-8", "2026-12-01T00:00:00.000Z", ritmo=-1))
        leido = almacen.obtener("p-8")
        assert leido["ritmo"] == -1 and isinstance(leido["ritmo"], int)

    def test_eliminar_borra_y_es_idempotente(self, almacen):
        almacen.guardar("p-3", guardado("u-3", "2026-12-01T00:00:00.000Z"))
        almacen.eliminar("p-3")
        almacen.eliminar("p-3")
        assert almacen.obtener("p-3") is None


class TestCuentaEliminada:
    def test_borra_por_el_indice_por_usuario_solo_el_test_de_esa_cuenta(self, almacen):
        almacen.guardar("p-4", guardado("u-4", "2026-12-01T00:00:00.000Z"))
        almacen.guardar("p-5", guardado("u-5", "2026-12-01T00:00:00.000Z"))
        assert almacen.eliminar_por_usuario("u-4", CAMBIO) == 1
        assert almacen.obtener("p-4") is None
        assert almacen.obtener("p-5")
        assert almacen.eliminar_por_usuario("u-4", CAMBIO) == 0

    def test_conserva_un_test_guardado_despues_del_cambio(self, almacen):
        almacen.guardar("p-6", guardado("u-6", "2026-12-20T00:00:00.000Z"))
        assert almacen.eliminar_por_usuario("u-6", CAMBIO) == 0
        assert almacen.obtener("p-6")

    def test_conserva_un_test_reemplazado_entre_la_consulta_y_el_borrado(self, almacen, tabla):
        almacen.guardar("p-7", guardado("u-7", "2026-12-01T00:00:00.000Z"))
        nuevo = {**clave_test("p-7"), **guardado("u-7", "2026-12-20T00:00:00.000Z")}
        real = boto3.resource("dynamodb", endpoint_url=os.environ["AWS_ENDPOINT_URL_DYNAMODB"]).Table(tabla)

        class ConCarrera:
            """Tras la consulta, otro proceso reemplaza el test."""

            def __getattr__(self, nombre):
                return getattr(real, nombre)

            def query(self, **kw):
                r = real.query(**kw)
                real.put_item(Item=nuevo)
                return r

        class Recurso:
            def Table(self, _nombre):
                return ConCarrera()

        assert AlmacenDynamo(tabla, Recurso()).eliminar_por_usuario("u-7", CAMBIO) == 0
        assert almacen.obtener("p-7")["actualizadoEn"] == "2026-12-20T00:00:00.000Z"


class TestTopeDeLlamadasALaIa:
    def test_cuenta_hasta_el_tope_y_cada_mes_va_por_separado(self, almacen):
        assert almacen.reservar_llamada_ia("2026-11", 2) is True
        assert almacen.reservar_llamada_ia("2026-11", 2) is True
        assert almacen.reservar_llamada_ia("2026-11", 2) is False
        assert almacen.reservar_llamada_ia("2026-12", 2) is True
