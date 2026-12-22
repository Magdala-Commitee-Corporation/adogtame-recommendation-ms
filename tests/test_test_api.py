import json

from tests.helpers import (
    ID_PERSONA,
    ConIdentidad,
    admin,
    crear_app_de_prueba,
    miembro,
    refugio,
    respuestas_validas,
    yo,
)


class TestValidacion:
    def test_guarda_las_7_respuestas_y_get_las_devuelve_tal_cual(self):
        a = crear_app_de_prueba()
        cuerpo = respuestas_validas(ritmo=1, vivienda="departamento", comentario="Busco un perro tranquilo")
        assert a.llamar("PUT", "/test", cuerpo).status_code == 204
        res = a.llamar("GET", "/test")
        assert res.status_code == 200
        assert res.json() == cuerpo
        assert list(res.json()) == list(cuerpo)  # mismo orden de campos

    def test_el_elemento_guardado_lleva_id_usuario_y_fecha_iso(self):
        a = crear_app_de_prueba()
        a.llamar("PUT", "/test", respuestas_validas())
        item = a.items[ID_PERSONA]
        assert item["idUsuario"] == yo["idUsuario"]
        assert len(item["actualizadoEn"]) == 24 and item["actualizadoEn"].endswith("Z")

    def test_el_comentario_es_opcional(self):
        a = crear_app_de_prueba()
        assert a.llamar("PUT", "/test", respuestas_validas()).status_code == 204
        assert "comentario" not in a.llamar("GET", "/test").json()
        assert a.llamar("PUT", "/test", respuestas_validas(comentario=None)).status_code == 204
        assert "comentario" not in a.items[ID_PERSONA]

    def test_un_test_incompleto_se_rechaza_con_msg_rec_06_y_detalle_por_campo(self):
        a = crear_app_de_prueba()
        incompleto = respuestas_validas()
        del incompleto["horasSolo"]
        res = a.llamar("PUT", "/test", incompleto)
        assert res.status_code == 400
        cuerpo = res.json()
        assert cuerpo["codigo"] == "VALIDACION"
        assert cuerpo["mensaje"] == "Responde todas las preguntas obligatorias."
        assert cuerpo["detalles"] == [{"campo": "horasSolo", "mensaje": "Responde todas las preguntas obligatorias."}]
        assert a.items == {}

    def test_los_detalles_siguen_el_orden_de_los_campos(self):
        res = crear_app_de_prueba().llamar("PUT", "/test", {"experiencia": 7, "ritmo": "x"})
        assert [d["campo"] for d in res.json()["detalles"]] == [
            "ritmo",
            "dedicacion",
            "vivienda",
            "horasSolo",
            "aceptaNecesidades",
            "experiencia",
        ]

    def test_rechaza_valores_fuera_de_las_opciones(self):
        a = crear_app_de_prueba()
        malos = [
            {"ritmo": 2}, {"ritmo": True}, {"ritmo": "1"}, {"vivienda": "castillo"}, {"vivienda": 3},
            {"horasSolo": "siempre"}, {"aceptaNecesidades": "si"}, {"aceptaNecesidades": 1}, {"experiencia": "1"},
            {"dedicacion": None},
        ]  # fmt: skip
        for malo in malos:
            assert a.llamar("PUT", "/test", {**respuestas_validas(), **malo}).status_code == 400, json.dumps(malo)

    def test_acepta_el_numero_1_0_de_json_como_1(self):
        a = crear_app_de_prueba()
        res = a.llamar(
            "PUT",
            "/test",
            content='{"ritmo":1.0,"dedicacion":0,"vivienda":"departamento","horasSolo":"mas_8","aceptaNecesidades":false,"experiencia":-1}',
            headers={"content-type": "application/json"},
        )
        assert res.status_code == 204
        assert a.llamar("GET", "/test").json()["ritmo"] == 1

    def test_un_cuerpo_que_no_es_json_se_rechaza(self):
        res = crear_app_de_prueba().llamar("PUT", "/test", content="no es json")
        assert res.status_code == 400
        assert res.json() == {"codigo": "VALIDACION", "mensaje": "El cuerpo de la petición debe ser JSON."}

    def test_un_cuerpo_vacio_tampoco_es_json(self):
        assert (
            crear_app_de_prueba().llamar("PUT", "/test").json()["mensaje"] == "El cuerpo de la petición debe ser JSON."
        )

    def test_un_json_que_no_es_un_objeto_se_rechaza_con_msg_rec_06(self):
        a = crear_app_de_prueba()
        for cuerpo, tipo in (([1], "array"), ("hola", "string"), (5, "number"), (True, "boolean"), (None, "null")):
            res = a.llamar("PUT", "/test", content=json.dumps(cuerpo), headers={"content-type": "application/json"})
            assert res.status_code == 400
            assert res.json()["mensaje"] == "Responde todas las preguntas obligatorias."
            assert res.json()["detalles"] == [
                {"campo": "", "mensaje": f"Invalid input: expected object, received {tipo}"}
            ]

    def test_el_comentario_admite_150_caracteres_y_no_mas_msg_rec_07(self):
        a = crear_app_de_prueba()
        assert a.llamar("PUT", "/test", respuestas_validas(comentario="a" * 150)).status_code == 204
        res = a.llamar("PUT", "/test", respuestas_validas(comentario="a" * 151))
        assert res.status_code == 400
        assert res.json()["mensaje"] == "El comentario admite hasta 150 caracteres."
        assert res.json()["detalles"] == [
            {"campo": "comentario", "mensaje": "El comentario admite hasta 150 caracteres."}
        ]

    def test_un_comentario_que_no_es_texto_tambien_es_msg_rec_07(self):
        res = crear_app_de_prueba().llamar("PUT", "/test", respuestas_validas(comentario=5))
        assert res.json()["mensaje"] == "El comentario admite hasta 150 caracteres."

    def test_el_comentario_cuenta_unidades_utf16_como_javascript(self):
        # 76 emojis = 152 unidades UTF-16 (aunque sean 76 caracteres).
        assert crear_app_de_prueba().llamar("PUT", "/test", respuestas_validas(comentario="😀" * 76)).status_code == 400
        assert crear_app_de_prueba().llamar("PUT", "/test", respuestas_validas(comentario="😀" * 75)).status_code == 204

    def test_si_falla_el_comentario_y_otro_campo_el_mensaje_es_el_del_comentario(self):
        res = crear_app_de_prueba().llamar("PUT", "/test", respuestas_validas(ritmo=9, comentario="a" * 200))
        assert res.json()["mensaje"] == "El comentario admite hasta 150 caracteres."
        assert len(res.json()["detalles"]) == 2

    def test_el_comentario_se_sanitiza_etiquetas_y_caracteres_de_control(self):
        a = crear_app_de_prueba()
        a.llamar("PUT", "/test", respuestas_validas(comentario="  Hola <script>alert(1)</script> mundo\u0000  "))
        assert a.llamar("GET", "/test").json()["comentario"] == "Hola alert(1) mundo"

    def test_un_comentario_que_queda_vacio_tras_sanitizar_no_se_guarda(self):
        a = crear_app_de_prueba()
        a.llamar("PUT", "/test", respuestas_validas(comentario=" <b></b> "))
        assert "comentario" not in a.llamar("GET", "/test").json()

    def test_guardar_de_nuevo_reemplaza_el_test(self):
        a = crear_app_de_prueba()
        a.llamar("PUT", "/test", respuestas_validas(ritmo=-1, comentario="antes"))
        a.llamar("PUT", "/test", respuestas_validas(ritmo=1))
        assert len(a.items) == 1
        t = a.llamar("GET", "/test").json()
        assert t["ritmo"] == 1
        assert "comentario" not in t


class TestAcceso:
    def test_el_refugio_no_hace_el_test_403_sin_permiso_en_todas_las_rutas(self):
        a = crear_app_de_prueba()
        for metodo, ruta, cuerpo in (
            ("PUT", "/test", respuestas_validas()),
            ("GET", "/test", None),
            ("DELETE", "/test", None),
            ("GET", "/recommendations", None),
        ):
            res = a.llamar(metodo, ruta, cuerpo, refugio)
            assert res.status_code == 403, f"{metodo} {ruta}"
            assert res.json()["codigo"] == "SIN_PERMISO"
            assert res.json()["mensaje"] == "No tienes permiso para realizar esta acción."

    def test_el_visitante_recibe_401(self):
        a = crear_app_de_prueba()
        res = a.llamar("GET", "/test", None, None)
        assert res.status_code == 401
        assert res.json() == {"codigo": "NO_AUTENTICADO", "mensaje": "Debes iniciar sesión para continuar."}
        assert a.llamar("GET", "/recommendations", None, None).status_code == 401

    def test_solo_el_dueno_ve_su_test_otro_usuario_incluido_el_administrador_no_lo_ve(self):
        a = crear_app_de_prueba()
        a.llamar("PUT", "/test", respuestas_validas(comentario="privado"))
        for otro in (miembro(7), admin):
            res = a.llamar("GET", "/test", None, otro)
            assert res.status_code == 404
            assert res.json()["mensaje"] == "Aún no has realizado el test."
            assert "privado" not in json.dumps(res.json())
        assert a.llamar("GET", "/test").status_code == 200

    def test_la_ruta_no_acepta_identificadores_ajenos_ni_en_la_ruta_ni_en_el_cuerpo(self):
        a = crear_app_de_prueba()
        a.llamar("PUT", "/test", respuestas_validas(comentario="privado"))
        assert a.llamar("GET", f"/test/{ID_PERSONA}", None, admin).status_code == 404
        # Un idPersona en el cuerpo no cambia a quién pertenece el test.
        a.llamar("PUT", "/test", {**respuestas_validas(), "idPersona": "otro", "idUsuario": "otro"}, miembro(3))
        assert sorted(a.items) == sorted([ID_PERSONA, miembro(3)["idPersona"]])
        assert "idPersona" not in a.items[miembro(3)["idPersona"]]
        assert a.items[miembro(3)["idPersona"]]["idUsuario"] == miembro(3)["idUsuario"]

    def test_el_administrador_es_adoptante_hace_su_propio_test(self):
        a = crear_app_de_prueba()
        assert a.llamar("PUT", "/test", respuestas_validas(), admin).status_code == 204
        assert a.llamar("GET", "/test", None, admin).status_code == 200

    def test_un_adoptante_sin_id_persona_recibe_403(self):
        a = crear_app_de_prueba()
        sin_persona = {**yo, "idPersona": None}
        for metodo in ("GET", "DELETE"):
            assert a.llamar(metodo, "/test", None, sin_persona).status_code == 403
        assert a.llamar("PUT", "/test", respuestas_validas(), sin_persona).status_code == 403
        assert a.llamar("GET", "/recommendations", None, sin_persona).status_code == 403

    def test_la_identidad_con_rol_desconocido_se_trata_como_visitante(self, capsys):
        a = crear_app_de_prueba()
        raro = {**yo, "rol": "SUPERUSUARIO"}
        assert a.llamar("GET", "/test", None, raro).status_code == 401
        assert '"mensaje":"identidad sin rol válido"' in capsys.readouterr().out


class TestEliminar:
    def test_borra_el_test_de_forma_definitiva_y_es_idempotente(self):
        a = crear_app_de_prueba()
        a.llamar("PUT", "/test", respuestas_validas())
        res = a.llamar("DELETE", "/test")
        assert res.status_code == 204
        assert res.content == b""
        assert a.items == {}
        assert a.llamar("GET", "/test").status_code == 404
        assert a.llamar("DELETE", "/test").status_code == 204

    def test_solo_borra_el_test_propio(self):
        a = crear_app_de_prueba()
        a.llamar("PUT", "/test", respuestas_validas())
        a.llamar("PUT", "/test", respuestas_validas(), miembro(2))
        a.llamar("DELETE", "/test", None, miembro(2))
        assert list(a.items) == [ID_PERSONA]


class TestBase:
    """Comportamiento base de la app (`crearApp` de `@adogtame/shared`): salud, 404 y CSRF."""

    def test_health_es_publico(self):
        res = crear_app_de_prueba().llamar("GET", "/health", None, None)
        assert res.status_code == 200
        assert res.json() == {"service": "recommendation", "stage": "test", "status": "ok"}

    def test_una_ruta_inexistente_es_404_con_el_contrato_de_errores(self):
        res = crear_app_de_prueba().llamar("GET", "/no-existe")
        assert res.status_code == 404
        assert res.json() == {"codigo": "NO_ENCONTRADO", "mensaje": "El recurso no existe."}

    def test_un_metodo_no_permitido_tambien_es_404_nunca_405(self):
        a = crear_app_de_prueba()
        for metodo, ruta in (
            ("POST", "/test"),
            ("PATCH", "/test"),
            ("POST", "/recommendations"),
            ("DELETE", "/health"),
        ):
            res = a.llamar(metodo, ruta)
            assert res.status_code == 404, f"{metodo} {ruta}"
            assert res.json()["codigo"] == "NO_ENCONTRADO"

    def test_no_hay_documentacion_automatica_ni_redireccion_de_barras(self):
        a = crear_app_de_prueba()
        for ruta in ("/docs", "/redoc", "/openapi.json", "/test/"):
            assert a.llamar("GET", ruta).status_code == 404

    def test_origin_ajeno_en_una_peticion_que_cambia_datos_es_403(self):
        a = crear_app_de_prueba()
        res = a.llamar(
            "PUT",
            "/test",
            respuestas_validas(),
            headers={"origin": "https://malo.example", "content-type": "application/json"},
        )
        assert res.status_code == 403
        assert res.json() == {"codigo": "SIN_PERMISO", "mensaje": "Origen no permitido."}
        assert a.items == {}

    def test_origin_de_la_web_pasa(self):
        a = crear_app_de_prueba()
        for origen in ("https://dev.adogtame.vieerr.xyz", "https://adogtame.vieerr.xyz", "http://localhost:5173"):
            res = a.llamar("DELETE", "/test", headers={"origin": origen})
            assert res.status_code == 204, origen

    def test_sin_origin_pero_con_la_cookie_de_sesion_es_403(self):
        a = crear_app_de_prueba()
        res = a.llamar("DELETE", "/test", headers={"cookie": "otra=1; adog_sesion=abc"})
        assert res.status_code == 403
        assert res.json()["mensaje"] == "Origen no permitido."

    def test_sin_origin_y_sin_cookie_de_sesion_pasa(self):
        a = crear_app_de_prueba()
        assert a.llamar("DELETE", "/test", headers={"cookie": "otra=1"}).status_code == 204

    def test_el_origin_se_comprueba_antes_de_enrutar(self):
        res = crear_app_de_prueba().llamar("POST", "/no-existe", headers={"origin": "https://malo.example"})
        assert res.status_code == 403

    def test_las_lecturas_no_comprueban_el_origin(self):
        a = crear_app_de_prueba()
        assert a.llamar("GET", "/test", headers={"origin": "https://malo.example"}).status_code == 404

    def test_un_error_no_controlado_es_500_sin_detalles_internos(self, capsys):
        a = crear_app_de_prueba()

        def roto(*_):
            raise RuntimeError("secreto interno")

        a.almacen.obtener = roto
        res = a.llamar("GET", "/test")
        assert res.status_code == 500
        assert res.json() == {"codigo": "ERROR_INTERNO", "mensaje": "Ocurrió un error inesperado."}
        registro = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert registro["nivel"] == "error"
        assert registro["servicio"] == "recommendation"
        assert registro["mensaje"] == "error no controlado"
        assert "secreto interno" in registro["error"]

    def test_sin_contexto_de_autorizador_todos_son_visitantes(self):
        from fastapi.testclient import TestClient

        cliente = TestClient(crear_app_de_prueba().app)
        assert cliente.get("/test").status_code == 401
        assert cliente.get("/health").status_code == 200

    def test_usa_el_tiempo_restante_del_contexto_de_lambda(self):
        from fastapi.testclient import TestClient

        from tests.helpers import IaFalsa, n_perros_para_contexto, respuesta_valida

        class Contexto:
            def get_remaining_time_in_millis(self):
                return 2500  # menos de 3 s: no se llama a la IA

        ia = IaFalsa(respuesta_valida)
        a = crear_app_de_prueba(perros=n_perros_para_contexto(8), ia=ia)
        a.llamar("PUT", "/test", respuestas_validas())
        cliente = TestClient(ConIdentidad(a.app, yo, Contexto()))
        res = cliente.get("/recommendations")
        assert res.json()["fuente"] == "respaldo"
        assert ia.solicitudes == []
