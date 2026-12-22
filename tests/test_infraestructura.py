"""Registro, errores, cliente interno y conexión con el entorno de Lambda."""

import json
from datetime import UTC, datetime

import pytest
from botocore.exceptions import ReadTimeoutError

from recomendacion.arranque import crear_app_desde_entorno, crear_consumidor_desde_entorno, tope_ia_mes
from recomendacion.errores import ApiError, estado_de_codigo, validacion
from recomendacion.interno import ClienteInterno
from recomendacion.registro import crear_logger, enmascarar_correo, enmascarar_telefono, fecha_iso, limpiar
from recomendacion.validacion import cortar_js, sanitizar_texto, trim_js
from tests.helpers import AlmacenMemoria, ConIdentidad, perro, respuestas_validas, yo

ENTORNO = {"INTERNAL_FN_DOGS": "dogs-fn", "RECOMMENDATION_TABLE": "T", "STAGE": "dev"}


class TestErrores:
    def test_el_cuerpo_solo_lleva_detalles_si_los_hay(self):
        assert ApiError(400, "X", "m").cuerpo() == {"codigo": "X", "mensaje": "m"}
        assert ApiError(400, "X", "m", []).cuerpo() == {"codigo": "X", "mensaje": "m"}
        assert validacion("m", [{"campo": "a", "mensaje": "b"}]).cuerpo()["detalles"] == [
            {"campo": "a", "mensaje": "b"}
        ]

    def test_estado_de_cada_codigo(self):
        assert estado_de_codigo("NO_ENCONTRADO") == 404
        assert estado_de_codigo("DEPENDENCIA_NO_DISPONIBLE") == 503
        assert estado_de_codigo("CODIGO_DE_OTRO_SERVICIO") == 500


class TestRegistro:
    def salida(self, **kw):
        lineas = []
        return crear_logger("recommendation", escribir=lineas.append, **kw), lineas

    def test_una_linea_json_con_nivel_servicio_mensaje_y_fecha(self):
        log, lineas = self.salida()
        log.warn("ia omitida", {"restante": 100})
        entrada = json.loads(lineas[0])
        assert list(entrada) == ["nivel", "servicio", "mensaje", "fecha", "restante"]
        assert entrada["nivel"] == "warn" and entrada["servicio"] == "recommendation"
        assert entrada["fecha"].endswith("Z")

    def test_respeta_el_nivel_minimo(self):
        log, lineas = self.salida()
        log.debug("no")
        log.info("sí")
        assert len(lineas) == 1
        log, lineas = self.salida(nivel_minimo="error")
        log.warn("no")
        log.error("sí")
        assert [json.loads(x)["nivel"] for x in lineas] == ["error"]

    def test_el_nivel_sale_de_log_level(self, monkeypatch):
        monkeypatch.setenv("LOG_LEVEL", "debug")
        log, lineas = self.salida()
        log.debug("sí")
        assert len(lineas) == 1

    def test_con_agrega_campos_base(self):
        log, lineas = self.salida()
        log.con({"requestId": "r1"}).info("hola", {"x": 1})
        assert json.loads(lineas[0])["requestId"] == "r1"

    def test_nunca_escribe_secretos_y_recorta_contactos(self):
        log, lineas = self.salida()
        log.info(
            "x",
            {"apiKey": "abc", "token": "t", "Cookie": "c", "correo": "ana@x.com", "telefono": "0991234567", "ok": "1"},
        )
        e = json.loads(lineas[0])
        assert (e["apiKey"], e["token"], e["Cookie"]) == ("[oculto]", "[oculto]", "[oculto]")
        assert e["correo"] == "a***@x.com" and e["telefono"] == "******67" and e["ok"] == "1"

    def test_enmascarados(self):
        assert enmascarar_correo("sin-arroba") == "***"
        assert enmascarar_telefono("123") == "***"

    def test_limpia_anidados_errores_y_la_profundidad(self):
        assert limpiar({"a": {"password": "p", "b": [{"hash": "h"}]}}) == {
            "a": {"password": "[oculto]", "b": [{"hash": "[oculto]"}]}
        }
        assert limpiar(ValueError("mal")) == {"nombre": "ValueError", "mensaje": "mal"}
        # Como en `@adogtame/shared`, el límite de profundidad (4) cuenta solo los arreglos anidados.
        assert limpiar([[[[[1]]]]]) == [[[["[...]"]]]]

    def test_fecha_iso_como_to_iso_string(self):
        assert fecha_iso(datetime(2026, 12, 15, 12, 0, 0, 123456, tzinfo=UTC)) == "2026-12-15T12:00:00.123Z"

    def test_escribe_por_omision_en_la_salida_estandar(self, capsys):
        crear_logger("s").info("hola")
        assert json.loads(capsys.readouterr().out)["mensaje"] == "hola"


class TestTexto:
    def test_trim_js_recorta_lo_que_recorta_javascript(self):
        assert trim_js("﻿  hola  \n") == "hola"
        assert trim_js("\x85hola") == "\x85hola"  # NEL: JavaScript no lo recorta

    def test_sanitizar(self):
        assert sanitizar_texto("  a\x00b\x1fc <i>d</i> \tf\n") == "abc d \tf"
        assert sanitizar_texto("é") == "é"  # NFC

    def test_cortar_js_en_unidades_utf16(self):
        assert cortar_js("😀😀", 2) == "😀"
        assert cortar_js("😀😀", 3) == "😀"  # un par sustituto partido se descarta


class TestClienteInterno:
    def cliente(self, respuestas, **kw):
        llamadas = []

        def invocar(funcion, carga):
            llamadas.append((funcion, carga))
            r = respuestas.pop(0)
            if isinstance(r, BaseException):
                raise r
            return r

        log, lineas = crear_logger("recommendation", escribir=lambda _l: None), []
        return (
            ClienteInterno("dogs", "recommendation", invocar=invocar, logger=log, entorno=ENTORNO, **kw),
            llamadas,
            lineas,
        )

    def test_invoca_con_el_payload_del_contrato_y_devuelve_los_datos(self):
        c, llamadas, _ = self.cliente([{"ok": True, "data": {"perros": []}}])
        assert c.llamar("candidatos", {"excluirPublicador": "u"}, "req-1") == {"perros": []}
        assert llamadas == [
            (
                "dogs-fn",
                {
                    "op": "candidatos",
                    "args": {"excluirPublicador": "u"},
                    "caller": "recommendation",
                    "requestId": "req-1",
                },
            )
        ]

    def test_genera_un_request_id_si_no_se_da(self):
        c, llamadas, _ = self.cliente([{"ok": True, "data": 1}])
        c.llamar("candidatos", {})
        assert len(llamadas[0][1]["requestId"]) == 36

    def test_sin_funcion_interna_configurada_es_503(self):
        c = ClienteInterno("dogs", "recommendation", invocar=lambda *_: None, entorno={})
        with pytest.raises(ApiError) as e:
            c.llamar("candidatos", {})
        assert (e.value.status, e.value.codigo) == (503, "DEPENDENCIA_NO_DISPONIBLE")
        assert e.value.mensaje == 'No hay función interna configurada para "dogs".'

    def test_la_lectura_se_reintenta_una_sola_vez(self):
        c, llamadas, _ = self.cliente([OSError("red"), {"ok": True, "data": "bien"}])
        assert c.llamar("candidatos", {}) == "bien"
        assert len(llamadas) == 2

    def test_dos_fallos_seguidos_son_502_y_no_hay_tercer_intento(self):
        c, llamadas, _ = self.cliente([OSError("red"), OSError("red"), OSError("red")])
        with pytest.raises(ApiError) as e:
            c.llamar("candidatos", {})
        assert (e.value.status, e.value.codigo) == (502, "DEPENDENCIA_NO_DISPONIBLE")
        assert len(llamadas) == 2

    def test_el_tiempo_agotado_es_504(self):
        c, _, _ = self.cliente([TimeoutError(), ReadTimeoutError(endpoint_url="x")])
        with pytest.raises(ApiError) as e:
            c.llamar("candidatos", {})
        assert e.value.status == 504

    def test_una_escritura_no_se_reintenta(self):
        c, llamadas, _ = self.cliente([OSError("red"), {"ok": True, "data": 1}])
        with pytest.raises(ApiError):
            c.llamar("marcarAdoptado", {})
        assert len(llamadas) == 1

    def test_el_error_del_otro_servicio_conserva_codigo_estado_y_detalles(self):
        error = {
            "ok": False,
            "error": {"codigo": "VALIDACION", "mensaje": "mal", "detalles": [{"campo": "a", "mensaje": "b"}]},
        }
        c, llamadas, _ = self.cliente([error])
        with pytest.raises(ApiError) as e:
            c.llamar("candidatos", {})
        assert (e.value.status, e.value.codigo, e.value.mensaje) == (400, "VALIDACION", "mal")
        assert e.value.detalles == [{"campo": "a", "mensaje": "b"}]
        assert len(llamadas) == 1  # una respuesta de error del servicio no se reintenta

    def test_un_error_con_codigo_desconocido_es_500(self):
        c, _, _ = self.cliente([{"ok": False, "error": {"codigo": "RARO", "mensaje": "m"}}])
        with pytest.raises(ApiError) as e:
            c.llamar("candidatos", {})
        assert e.value.status == 500

    def test_la_invocacion_real_a_lambda(self, monkeypatch):
        class Cuerpo:
            def __init__(self, texto):
                self.texto = texto

            def read(self):
                return self.texto.encode()

        class LambdaFalsa:
            def __init__(self):
                self.respuestas = [
                    {"FunctionError": "Unhandled", "Payload": Cuerpo("{}")},
                    {"Payload": Cuerpo('{"ok":true,"data":7}')},
                ]
                self.pedidos = []

            def invoke(self, **kw):
                self.pedidos.append(kw)
                return self.respuestas.pop(0)

        falsa = LambdaFalsa()
        configuraciones = []

        class Boto:
            @staticmethod
            def client(servicio, config):
                configuraciones.append((servicio, config.read_timeout))
                return falsa

        monkeypatch.setattr("recomendacion.interno.boto3", Boto)
        c = ClienteInterno("dogs", "recommendation", entorno=ENTORNO)
        # El primer intento devuelve FunctionError (502); la lectura se reintenta y el segundo responde.
        assert c.llamar("candidatos", {"a": 1}, "r") == 7
        assert configuraciones == [("lambda", 25)]
        assert falsa.pedidos[0]["FunctionName"] == "dogs-fn"
        assert falsa.pedidos[0]["InvocationType"] == "RequestResponse"
        assert json.loads(falsa.pedidos[0]["Payload"])["op"] == "candidatos"

    def test_toma_la_funcion_del_entorno_del_proceso(self, monkeypatch):
        monkeypatch.setenv("INTERNAL_FN_DOGS", "desde-el-entorno")
        c = ClienteInterno("dogs", "recommendation", invocar=lambda f, _c: {"ok": True, "data": f})
        assert c.llamar("candidatos", {}) == "desde-el-entorno"


class TestArranque:
    @pytest.mark.parametrize(
        ("valor", "esperado"),
        [("1500", 1500), ("20", 20), (None, None), ("", None), ("0", None), ("abc", None), ("nan", None)],
    )
    def test_tope_ia_mes_como_number_o_undefined(self, valor, esperado):
        assert tope_ia_mes(valor) == esperado

    def test_la_app_del_entorno_usa_dogs_y_la_etapa(self):
        from fastapi.testclient import TestClient

        class Dogs:
            def __init__(self):
                self.llamadas = []

            def llamar(self, op, args):
                self.llamadas.append((op, args))
                return {"perros": [perro()]}

        almacen, dogs = AlmacenMemoria(), Dogs()
        app = crear_app_desde_entorno(ENTORNO, "", almacen=almacen, dogs=dogs)
        cliente = TestClient(ConIdentidad(app, yo))
        assert cliente.get("/health").json()["stage"] == "dev"
        cliente.put("/test", json=respuestas_validas())
        r = cliente.get("/recommendations").json()
        assert r["fuente"] == "respaldo" and len(r["recomendaciones"]) == 1
        assert dogs.llamadas[0][0] == "candidatos"

    def test_con_clave_hay_ia_y_con_modelo_del_entorno(self):
        from recomendacion.ia import Gemini

        app = crear_app_desde_entorno(
            {**ENTORNO, "GEMINI_MODEL": "m"}, "clave", almacen=AlmacenMemoria(), dogs=object()
        )
        assert app is not None
        gemini = Gemini("clave", "m")
        assert gemini.modelo == "m"

    def test_los_registros_de_la_ia_salen_como_warn(self, capsys):
        from fastapi.testclient import TestClient

        class Dogs:
            def llamar(self, *_):
                return {"perros": [perro()]}

        class Ia:
            async def recomendar(self, *_):
                raise RuntimeError("cuota")

        import recomendacion.arranque as arranque

        original = arranque.crear_gemini
        arranque.crear_gemini = lambda *_a, **_k: Ia()
        try:
            app = crear_app_desde_entorno(ENTORNO, "clave", almacen=AlmacenMemoria(), dogs=Dogs())
        finally:
            arranque.crear_gemini = original
        cliente = TestClient(ConIdentidad(app, yo))
        cliente.put("/test", json=respuestas_validas())
        assert cliente.get("/recommendations").json()["fuente"] == "respaldo"
        registros = [json.loads(linea) for linea in capsys.readouterr().out.splitlines()]
        assert any(
            r["nivel"] == "warn" and r["mensaje"] == "la IA falló" and r["error"] == "Error: cuota" for r in registros
        )

    def test_el_consumidor_del_entorno_borra_el_test_de_la_cuenta(self):
        almacen = AlmacenMemoria()
        almacen.guardar(
            "p", {**respuestas_validas(), "idUsuario": yo["idUsuario"], "actualizadoEn": "2026-12-01T00:00:00.000Z"}
        )
        handler = crear_consumidor_desde_entorno(ENTORNO, almacen=almacen)
        cuerpo = {
            "idEvento": "00000000-0000-4000-8000-0000000000e1",
            "tipo": "CuentaEliminada",
            "fecha": "2026-12-15T12:00:00.000Z",
            "datos": {"idUsuario": yo["idUsuario"], "fechaCambio": "2026-12-15T12:00:00.000Z"},
        }
        handler({"Records": [{"messageId": "m", "body": json.dumps(cuerpo)}]}, None)
        assert almacen.items == {}

    def test_sin_almacen_explicito_usa_dynamodb(self, monkeypatch):
        usados = []
        monkeypatch.setattr(
            "recomendacion.arranque.AlmacenDynamo", lambda tabla: usados.append(tabla) or AlmacenMemoria()
        )
        crear_consumidor_desde_entorno(ENTORNO)
        crear_app_desde_entorno(ENTORNO, "", dogs=object())
        assert usados == ["T", "T"]
