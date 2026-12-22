"""Tipos de datos del servicio. Los datos que cruzan HTTP o DynamoDB son diccionarios JSON."""

from typing import Literal, NotRequired, Protocol, TypedDict


class PerroCandidato(TypedDict):
    """Candidato de `Dogs` (contrato `PerroCandidatoSchema` de `@adogtame/shared`)."""

    idPerro: str
    nombre: str
    fechaNacimiento: str
    tamano: Literal["pequeno", "mediano", "grande"]
    pesoKg: float
    pelaje: Literal["corto", "mediano", "largo"]
    sexo: Literal["macho", "hembra"]
    razaNombre: str
    colorNombre: str
    vacunasAlDia: bool
    esterilizado: bool
    caracteristicas: str | None
    descripcion: NotRequired[str | None]
    necesidadesEspeciales: str | None
    fechaPublicacion: str
    fotoPrincipal: str | None


class RespuestasTest(TypedDict):
    """Las 7 respuestas del test (adog_REC.md §4), con los nombres que usa la web."""

    ritmo: Literal[-1, 0, 1]
    dedicacion: Literal[-1, 0, 1]
    vivienda: Literal["departamento", "casa_sin_patio", "casa_con_patio"]
    horasSolo: Literal["menos_4", "entre_4_8", "mas_8"]
    aceptaNecesidades: bool
    experiencia: Literal[-1, 0, 1]
    comentario: NotRequired[str]


class TestGuardado(RespuestasTest):
    """Un elemento por persona: `PERSONA#<idPersona>` / `TEST` (adog_MS.md §6.2)."""

    __test__ = False  # que pytest no lo tome por una clase de pruebas
    idUsuario: str
    actualizadoEn: str


class SolicitudIA(TypedDict):
    adoptante: dict
    candidatos: list[dict]


class ServicioIA(Protocol):
    """
    Servicio de IA (adog_ARCH.md §3.5, adog_REC.md §7). Debe lanzar una excepción ante cualquier falla,
    tiempo agotado o respuesta que no sea el JSON esperado; quien lo usa aplica entonces el respaldo.
    """

    async def recomendar(self, solicitud: SolicitudIA, timeout_ms: int | None = None) -> dict: ...
