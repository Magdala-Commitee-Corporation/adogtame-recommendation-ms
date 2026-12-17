"""
Dominio puro del módulo de recomendación (adog_REC.md §4 a §8): el test, los rasgos del perro,
las exclusiones, la fórmula de afinidad, la preselección y los textos de respaldo.
Sin entrada/salida: todo se prueba con datos fijos.
"""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ValidationError

from recomendacion.tipos import PerroCandidato, RespuestasTest
from recomendacion.validacion import cortar_js, largo_js, sanitizar_texto, trim_js

VIVIENDAS = ("departamento", "casa_sin_patio", "casa_con_patio")
HORAS_SOLO = ("menos_4", "entre_4_8", "mas_8")
MAX_COMENTARIO = 150
MAX_PRESELECCION = 20  # RN-51
MAX_RECOMENDADOS = 6
MAX_POR_QUE = 200  # RN-49
MAX_SABER = 160
MAX_TEXTO_PERRO_IA = 300  # adog_REC.md §5

MSG_FALTAN_RESPUESTAS = "Responde todas las preguntas obligatorias."  # MSG-REC-06
MSG_COMENTARIO_LARGO = "El comentario admite hasta 150 caracteres."  # MSG-REC-07
# MSG-REC-03
MSG_SIN_CANDIDATOS = (
    "Por ahora no hay perros que cumplan tus condiciones. Realiza el test nuevamente o explora el listado de perros."
)

MS_DIA = 86_400_000


# ---------- Validación del test (RF-13) ----------


def _escala(valor: Any) -> int:
    # Como `z.literal(-1 | 0 | 1)`: un booleano no es un número; 1.0 de JSON sí es 1.
    if isinstance(valor, bool) or not isinstance(valor, int | float) or valor not in (-1, 0, 1):
        raise ValueError(MSG_FALTAN_RESPUESTAS)
    return int(valor)


def _opcion(opciones: tuple[str, ...]):
    def validar(valor: Any) -> str:
        if not isinstance(valor, str) or valor not in opciones:
            raise ValueError(MSG_FALTAN_RESPUESTAS)
        return valor

    return validar


def _booleano(valor: Any) -> bool:
    if not isinstance(valor, bool):
        raise ValueError(MSG_FALTAN_RESPUESTAS)
    return valor


def _comentario(valor: Any) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str) or largo_js(valor) > MAX_COMENTARIO:
        raise ValueError(MSG_COMENTARIO_LARGO)
    return cortar_js(sanitizar_texto(valor), MAX_COMENTARIO) or None


Escala = Annotated[Literal[-1, 0, 1], BeforeValidator(_escala)]


class TestEntrada(BaseModel):
    """Cuerpo de `PUT /test`. Las claves desconocidas se ignoran (no se guardan)."""

    __test__ = False  # que pytest no lo tome por una clase de pruebas

    ritmo: Escala
    dedicacion: Escala
    vivienda: Annotated[str, BeforeValidator(_opcion(VIVIENDAS))]
    horasSolo: Annotated[str, BeforeValidator(_opcion(HORAS_SOLO))]
    aceptaNecesidades: Annotated[bool, BeforeValidator(_booleano)]
    experiencia: Escala
    comentario: Annotated[str | None, BeforeValidator(_comentario)] = None


def _tipo_json(valor: Any) -> str:
    if valor is None:
        return "null"
    if isinstance(valor, bool):
        return "boolean"
    if isinstance(valor, list):
        return "array"
    if isinstance(valor, int | float):
        return "number"
    return "string"


def validar_test(cuerpo: Any) -> tuple[RespuestasTest | None, list[dict[str, str]], str]:
    """
    Valida el cuerpo del test. Devuelve `(respuestas, detalles, mensaje)`: con errores `respuestas` es
    `None`, `detalles` lleva un elemento `{ campo, mensaje }` por campo y `mensaje` es el del comentario si
    falló (MSG-REC-07) o MSG-REC-06 en cualquier otro caso.
    """
    if not isinstance(cuerpo, dict):
        detalle = {"campo": "", "mensaje": f"Invalid input: expected object, received {_tipo_json(cuerpo)}"}
        return None, [detalle], MSG_FALTAN_RESPUESTAS
    try:
        modelo = TestEntrada.model_validate(cuerpo)
    except ValidationError as error:
        detalles = []
        for e in error.errors():
            campo = ".".join(str(p) for p in e["loc"])
            mensaje = MSG_COMENTARIO_LARGO if campo == "comentario" else MSG_FALTAN_RESPUESTAS
            detalles.append({"campo": campo, "mensaje": mensaje})
        comentario = next((d["mensaje"] for d in detalles if d["campo"] == "comentario"), MSG_FALTAN_RESPUESTAS)
        return None, detalles, comentario
    respuestas: dict[str, Any] = {
        "ritmo": modelo.ritmo,
        "dedicacion": modelo.dedicacion,
        "vivienda": modelo.vivienda,
        "horasSolo": modelo.horasSolo,
        "aceptaNecesidades": modelo.aceptaNecesidades,
        "experiencia": modelo.experiencia,
    }
    if modelo.comentario:
        respuestas["comentario"] = modelo.comentario
    return respuestas, [], ""  # type: ignore[return-value]


# ---------- Rasgos del perro (§5) ----------

GrupoEdad = Literal["cachorro", "joven", "adulto", "senior"]


@dataclass(frozen=True)
class Rasgos:
    perro: PerroCandidato
    grupo_edad: GrupoEdad
    edad_n: float
    es_cachorro: bool
    tamano_n: int
    pelaje_n: int
    necesidades_n: int  # 0 | 1
    cuidados_n: int  # -1 | 1
    espera: float
    dias_publicado: int


def ms_de(fecha: str) -> int:
    """Equivalente a `Date.parse`: milisegundos desde la época; sin zona se asume UTC."""
    instante = datetime.fromisoformat(fecha)
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=UTC)
    return round(instante.timestamp() * 1000)


def _cumple(fecha_nacimiento: str, anios: int) -> date:
    """Fecha de nacimiento más `anios` años; el 29 de febrero pasa al 1 de marzo, como `Date.UTC`."""
    n = date.fromisoformat(fecha_nacimiento)
    try:
        return date(n.year + anios, n.month, n.day)
    except ValueError:
        return date(n.year + anios, 3, 1)


def _edad_de(fecha_nacimiento: str, instante: datetime) -> tuple[GrupoEdad, float]:
    """Cachorro (< 1 año), joven (1 a < 3), adulto (3 a 8) y senior (> 8)."""
    hoy = instante.astimezone(UTC).date()  # por día
    if hoy < _cumple(fecha_nacimiento, 1):
        return "cachorro", 1
    if hoy < _cumple(fecha_nacimiento, 3):
        return "joven", 0.5
    if hoy <= _cumple(fecha_nacimiento, 8):
        return "adulto", -0.5
    return "senior", -1


TAMANO_N = {"pequeno": -1, "mediano": 0, "grande": 1}
PELAJE_N = {"corto": -1, "mediano": 0, "largo": 1}


def rasgos_de(perro: PerroCandidato, ahora: datetime) -> Rasgos:
    grupo_edad, edad_n = _edad_de(perro["fechaNacimiento"], ahora)
    dias_publicado = max(0, math.floor((round(ahora.timestamp() * 1000) - ms_de(perro["fechaPublicacion"])) / MS_DIA))
    return Rasgos(
        perro=perro,
        grupo_edad=grupo_edad,
        edad_n=edad_n,
        es_cachorro=grupo_edad == "cachorro",
        tamano_n=TAMANO_N[perro["tamano"]],
        pelaje_n=PELAJE_N[perro["pelaje"]],
        necesidades_n=1 if trim_js(perro.get("necesidadesEspeciales") or "") else 0,
        cuidados_n=-1 if perro["esterilizado"] and perro["vacunasAlDia"] else 1,
        espera=min(1, dias_publicado / 180),
        dias_publicado=dias_publicado,
    )


# ---------- Exclusiones y afinidad (§6) ----------

# Pesos y penalizaciones iniciales, ajustables en el código (RN-46).
PESOS = {
    "ritmo": 1.0,
    "dedicacion": 0.7,
    "experiencia": 0.5,
    "espera": 0.3,
    "deptoGrande": -1.5,
    "sinPatioGrande": -0.5,
}


def esta_excluido(t: RespuestasTest, r: Rasgos) -> bool:
    return (t["horasSolo"] == "mas_8" and r.es_cachorro) or (not t["aceptaNecesidades"] and r.necesidades_n == 1)


def _penalizacion_vivienda(t: RespuestasTest, r: Rasgos) -> float:
    if r.perro["tamano"] != "grande":
        return 0  # RN-44: penaliza, no excluye
    if t["vivienda"] == "departamento":
        return PESOS["deptoGrande"]
    if t["vivienda"] == "casa_sin_patio":
        return PESOS["sinPatioGrande"]
    return 0


def afinidad(t: RespuestasTest, r: Rasgos) -> float:
    return (
        PESOS["ritmo"] * t["ritmo"] * (r.edad_n + 0.5 * r.tamano_n)
        + (PESOS["dedicacion"] * t["dedicacion"] * (r.necesidades_n + r.cuidados_n + r.pelaje_n)) / 3
        + (PESOS["experiencia"] * t["experiencia"] * (r.necesidades_n + r.tamano_n)) / 2
        + PESOS["espera"] * r.espera
        + _penalizacion_vivienda(t, r)
    )


@dataclass(frozen=True)
class Puntuado(Rasgos):
    puntaje: float = 0.0


def preseleccionar(
    t: RespuestasTest, perros: list[PerroCandidato], ahora: datetime, tope: int = MAX_PRESELECCION
) -> list[Puntuado]:
    """Filtra, puntúa y ordena (a igual puntaje, el publicado hace más tiempo primero, RN-45)."""
    puntuados = []
    for perro in perros:
        r = rasgos_de(perro, ahora)
        if not esta_excluido(t, r):
            puntuados.append(Puntuado(**vars(r), puntaje=afinidad(t, r)))
    puntuados.sort(key=lambda p: (-p.puntaje, ms_de(p.perro["fechaPublicacion"]), p.perro["idPerro"]))
    return puntuados[:tope]


# ---------- Respaldo con plantillas (§8) ----------


def texto_por_que(t: RespuestasTest, r: Rasgos) -> str:
    joven = r.grupo_edad in ("cachorro", "joven")
    if t["ritmo"] == 1 and joven:
        return "Tiene energía para acompañar tu ritmo activo."
    if t["ritmo"] == -1 and not joven:
        return "Es de carácter tranquilo, ideal para tu vida en casa."
    if r.espera == 1:
        return "Lleva mucho tiempo esperando un hogar."
    return "Se ajusta a tu espacio y al tiempo que puedes dedicarle."


def texto_saber(r: Rasgos) -> str:
    if r.necesidades_n == 1:
        return "Tiene necesidades especiales; pregunta al publicador qué cuidados y costos implica."
    if r.es_cachorro:
        return "Es cachorro: necesitará entrenamiento, paciencia y varias salidas al día."
    if r.perro["tamano"] == "grande":
        return "Es grande: necesita espacio y paseos diarios."
    if r.grupo_edad == "senior":
        return "Es senior: conviene prever controles veterinarios más frecuentes."
    if r.cuidados_n == 1:
        return "Tiene cuidados pendientes (esterilización o vacunas) que deberás cubrir."
    if r.perro["pelaje"] == "largo":
        return "Su pelaje largo necesita cepillado frecuente."
    return "Todo perro necesita unas semanas para adaptarse a un hogar nuevo."
