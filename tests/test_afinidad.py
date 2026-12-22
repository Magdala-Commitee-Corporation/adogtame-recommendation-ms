import pytest

from recomendacion.dominio import (
    afinidad,
    esta_excluido,
    preseleccionar,
    rasgos_de,
    texto_por_que,
    texto_saber,
)
from tests.helpers import AHORA, perro, respuestas_validas


def puntaje(t, p=None):
    return afinidad(t, rasgos_de(p or perro(), AHORA))


def cerca(a, b):
    assert a == pytest.approx(b, abs=1e-9)


# Datos fijos con valores calculados a mano (adog_REC.md §5 y §6.2).
cachorro_pequeno = perro(nombre="A", fechaNacimiento="2026-10-15", tamano="pequeno")  # edad +1, tamaño -1
joven_mediano_esperando = perro(
    nombre="B", fechaNacimiento="2024-12-15", fechaPublicacion="2026-06-18T12:00:00Z"
)  # +0,5 / 0 / 180 días
adulto_grande = perro(nombre="C", tamano="grande")  # -0,5 / +1
senior_pequeno = perro(nombre="D", fechaNacimiento="2015-01-01", tamano="pequeno")  # -1 / -1


class TestRasgos:
    def test_grupos_de_edad_en_los_limites(self):
        def g(fecha):
            return rasgos_de(perro(fechaNacimiento=fecha), AHORA).grupo_edad

        assert g("2025-12-16") == "cachorro"  # 11 meses
        assert g("2025-12-15") == "joven"  # 12 meses
        assert g("2023-12-16") == "joven"
        assert g("2023-12-15") == "adulto"  # 36 meses
        assert g("2018-12-15") == "adulto"  # justo 8 años
        assert g("2018-12-14") == "senior"  # 8 años y un día

    def test_nacido_un_29_de_febrero_cumple_el_1_de_marzo(self):
        # Como `Date.UTC` de JavaScript: 29/02/2024 + 1 año = 01/03/2025.
        def g(hoy):
            return rasgos_de(perro(fechaNacimiento="2024-02-29"), hoy).grupo_edad

        from datetime import UTC, datetime

        assert g(datetime(2025, 2, 28, tzinfo=UTC)) == "cachorro"
        assert g(datetime(2025, 3, 1, tzinfo=UTC)) == "joven"

    def test_espera_dias_publicado_entre_180_con_tope_en_1(self):
        def e(fecha):
            return rasgos_de(perro(fechaPublicacion=fecha), AHORA).espera

        cerca(e("2026-12-15T12:00:00Z"), 0)
        cerca(e("2026-09-16T12:00:00Z"), 0.5)  # 90 días
        cerca(e("2025-01-01T00:00:00Z"), 1)
        cerca(e("2027-01-01T00:00:00Z"), 0)  # publicado en el futuro: nunca negativo

    def test_cuidados_y_necesidades(self):
        assert rasgos_de(perro(), AHORA).cuidados_n == -1
        assert rasgos_de(perro(esterilizado=False), AHORA).cuidados_n == 1
        assert rasgos_de(perro(vacunasAlDia=False), AHORA).cuidados_n == 1
        assert rasgos_de(perro(necesidadesEspeciales="  "), AHORA).necesidades_n == 0
        assert rasgos_de(perro(necesidadesEspeciales="Ciego"), AHORA).necesidades_n == 1


class TestFormula:
    def test_ritmo_activo_favorece_cachorros_y_jovenes_tranquilo_adultos_y_seniors(self):
        activo = respuestas_validas(ritmo=1)
        cerca(puntaje(activo, cachorro_pequeno), 0.5)
        cerca(puntaje(activo, joven_mediano_esperando), 0.5 + 0.3)
        cerca(puntaje(activo, adulto_grande), 0)
        cerca(puntaje(activo, senior_pequeno), -1.5)
        cerca(puntaje(respuestas_validas(ritmo=-1), senior_pequeno), 1.5)

    def test_dedicacion_y_experiencia_pesan_07_y_05(self):
        exigente = perro(necesidadesEspeciales="Ciego", esterilizado=False, pelaje="largo", tamano="grande")
        # dedicación: 0,7 * 1 * (1 + 1 + 1) / 3 ; experiencia: 0,5 * 1 * (1 + 1) / 2
        cerca(puntaje(respuestas_validas(dedicacion=1), exigente), 0.7)
        cerca(puntaje(respuestas_validas(experiencia=1), exigente), 0.5)
        cerca(puntaje(respuestas_validas(dedicacion=-1, experiencia=-1), exigente), -1.2)

    def test_vivienda_penaliza_a_los_grandes_sin_excluirlos(self):
        cerca(puntaje(respuestas_validas(vivienda="departamento"), adulto_grande), -1.5)
        cerca(puntaje(respuestas_validas(vivienda="casa_sin_patio"), adulto_grande), -0.5)
        cerca(puntaje(respuestas_validas(vivienda="casa_con_patio"), adulto_grande), 0)
        cerca(puntaje(respuestas_validas(vivienda="departamento"), perro()), 0)
        t = respuestas_validas(vivienda="departamento")
        assert esta_excluido(t, rasgos_de(adulto_grande, AHORA)) is False

    def test_la_espera_siempre_suma(self):
        cerca(puntaje(respuestas_validas(), joven_mediano_esperando), 0.3)

    def test_el_comentario_no_influye_en_la_afinidad(self):
        a = respuestas_validas(ritmo=1, comentario="Busco un perro dormilón")
        b = respuestas_validas(ritmo=1)
        for p in (cachorro_pequeno, adulto_grande, senior_pequeno):
            cerca(puntaje(a, p), puntaje(b, p))


class TestPreseleccion:
    def test_exclusiones(self):
        especial = perro(necesidadesEspeciales="Sordo")

        def nombres(t):
            return sorted(
                r.perro["nombre"] for r in preseleccionar(t, [cachorro_pequeno, adulto_grande, especial], AHORA)
            )

        assert nombres(respuestas_validas(horasSolo="mas_8")) == sorted([adulto_grande["nombre"], especial["nombre"]])
        assert nombres(respuestas_validas(aceptaNecesidades=False)) == sorted(
            [cachorro_pequeno["nombre"], adulto_grande["nombre"]]
        )
        assert len(nombres(respuestas_validas(horasSolo="entre_4_8", aceptaNecesidades=True))) == 3

    def test_ordena_por_afinidad_de_mayor_a_menor(self):
        orden = preseleccionar(
            respuestas_validas(ritmo=1),
            [senior_pequeno, adulto_grande, cachorro_pequeno, joven_mediano_esperando],
            AHORA,
        )
        assert [r.perro["nombre"] for r in orden] == ["B", "A", "C", "D"]

    def test_a_igual_afinidad_va_primero_el_publicado_hace_mas_tiempo(self):
        reciente = perro(nombre="reciente", fechaPublicacion="2026-12-15T11:00:00Z")
        viejo = perro(nombre="viejo", fechaPublicacion="2026-12-15T10:00:00Z")
        # Menos de un día publicados: misma espera (0) y misma afinidad.
        orden = [r.perro["nombre"] for r in preseleccionar(respuestas_validas(), [reciente, viejo], AHORA)]
        assert orden == ["viejo", "reciente"]

    def test_toma_como_maximo_20(self):
        assert len(preseleccionar(respuestas_validas(), [perro() for _ in range(35)], AHORA)) == 20


class TestPlantillas:
    def r(self, **extra):
        return rasgos_de(perro(**extra), AHORA)

    def test_por_que_encaja_la_primera_condicion_que_aplique(self):
        assert (
            texto_por_que(respuestas_validas(ritmo=1), self.r(fechaNacimiento="2025-06-01"))
            == "Tiene energía para acompañar tu ritmo activo."
        )
        assert (
            texto_por_que(respuestas_validas(ritmo=-1), self.r())
            == "Es de carácter tranquilo, ideal para tu vida en casa."
        )
        assert (
            texto_por_que(respuestas_validas(ritmo=0), self.r(fechaPublicacion="2025-01-01T00:00:00Z"))
            == "Lleva mucho tiempo esperando un hogar."
        )
        assert (
            texto_por_que(respuestas_validas(ritmo=0), self.r())
            == "Se ajusta a tu espacio y al tiempo que puedes dedicarle."
        )

    def test_lo_que_debes_saber_orden_de_prioridad_y_siempre_hay_texto(self):
        assert "necesidades especiales" in texto_saber(self.r(necesidadesEspeciales="Ciego", tamano="grande"))
        assert "cachorro" in texto_saber(self.r(fechaNacimiento="2026-10-01"))
        assert "grande" in texto_saber(self.r(tamano="grande"))
        assert "senior" in texto_saber(self.r(fechaNacimiento="2010-01-01"))
        assert "cuidados pendientes" in texto_saber(self.r(esterilizado=False))
        assert "pelaje largo" in texto_saber(self.r(pelaje="largo"))
        assert "adaptarse a un hogar nuevo" in texto_saber(self.r())
