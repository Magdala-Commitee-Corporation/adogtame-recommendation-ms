"""
Pruebas de contrato Recommendation <-> Dogs (ADO-27): los argumentos que envía este servicio cumplen el contrato
de `candidatos` (`@adogtame/shared/contracts`), los candidatos de prueba cumplen `PerroCandidatoSchema` y un fallo de
Dogs no rompe la respuesta de forma inesperada (DEPENDENCIA_NO_DISPONIBLE).
"""

import re

from recomendacion.errores import dependencia_no_disponible
from tests.helpers import crear_app_de_prueba, perro, respuestas_validas

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
CAMPOS_CANDIDATO = {
    "idPerro", "nombre", "fechaNacimiento", "tamano", "pesoKg", "pelaje", "sexo", "razaNombre", "colorNombre",
    "vacunasAlDia", "esterilizado", "caracteristicas", "necesidadesEspeciales", "fechaPublicacion", "fotoPrincipal",
}  # fmt: skip


def test_los_candidatos_de_prueba_tienen_la_forma_del_contrato_de_dogs_con_y_sin_descripcion():
    for extra in ({}, {"descripcion": "Muy cariñoso"}, {"descripcion": None}):
        p = perro(**extra)
        assert set(p) >= CAMPOS_CANDIDATO
        assert UUID.match(p["idPerro"])
        assert p["tamano"] in ("pequeno", "mediano", "grande")
        assert p["pelaje"] in ("corto", "mediano", "largo")
        assert p["sexo"] in ("macho", "hembra")


def test_los_argumentos_enviados_a_dogs_cumplen_el_contrato_de_candidatos():
    t = crear_app_de_prueba(perros=[perro(descripcion="Juguetón") for _ in range(8)])
    assert (
        t.llamar("PUT", "/test", {**respuestas_validas(), "horasSolo": "mas_8", "aceptaNecesidades": False}).status_code
        == 204
    )
    res = t.llamar("GET", "/recommendations")
    assert res.status_code == 200
    assert len(t.llamadas_dogs) == 1
    args = t.llamadas_dogs[0]
    # `excluirPublicador` uuid; los dos booleanos; `limite` lo completa Dogs (por omisión 200).
    assert set(args) == {"excluirPublicador", "excluirCachorros", "excluirNecesidadesEspeciales"}
    assert UUID.match(args["excluirPublicador"])
    assert args["excluirCachorros"] is True, "más de 8 horas solo: sin cachorros"
    assert args["excluirNecesidadesEspeciales"] is True
    assert len(res.json()["recomendaciones"]) == 6


def test_si_dogs_no_responde_la_peticion_termina_con_dependencia_no_disponible_y_no_con_error_interno():
    async def caido(_args):
        raise dependencia_no_disponible(502)

    t = crear_app_de_prueba(candidatos=caido)
    t.llamar("PUT", "/test", respuestas_validas())
    res = t.llamar("GET", "/recommendations")
    assert res.status_code == 502
    assert res.json()["codigo"] == "DEPENDENCIA_NO_DISPONIBLE"
