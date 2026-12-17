"""
Flujo F8 (adog_MS.md §8): candidatos de `Dogs` -> exclusiones y afinidad -> 20 mejores -> IA elige 6
-> validación -> respaldo con plantillas. La lista nunca se guarda (RN-47).
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from recomendacion.dominio import (
    MAX_RECOMENDADOS,
    MAX_TEXTO_PERRO_IA,
    MSG_SIN_CANDIDATOS,
    Puntuado,
    preseleccionar,
    texto_por_que,
    texto_saber,
)
from recomendacion.ia import validar_respuesta_ia
from recomendacion.tipos import PerroCandidato, RespuestasTest, ServicioIA, SolicitudIA
from recomendacion.validacion import cortar_js, trim_js

TIMEOUT_IA_MS = 20_000  # RNF-02
MARGEN_MS = 2_000  # para responder antes de que API Gateway corte
MIN_UTIL_MS = 1_000

ETIQUETA = {
    "ritmo": {-1: "tranquilo", 0: "moderado", 1: "activo"},
    "dedicacion": {-1: "poco", 0: "normal", 1: "mucho"},
    "experiencia": {-1: "primera_vez", 0: "ha_tenido", 1: "mucha_experiencia"},
}


@dataclass
class DepsRecomendar:
    candidatos: Callable[[dict[str, Any]], Awaitable[list[PerroCandidato]]]
    # Sin servicio (clave vacía) se usa directamente el respaldo.
    ia: ServicioIA | None = None
    # Reserva una llamada del tope mensual (RNF-18). Sin función, no hay tope.
    reservar_llamada: Callable[[], Awaitable[bool]] | None = None
    # Milisegundos que le quedan a la petición (Lambda).
    tiempo_restante_ms: Callable[[], float] | None = None
    ahora: Callable[[], datetime] | None = None
    log: Callable[..., None] | None = None


def _recortar(texto: str | None) -> str | None:
    return cortar_js(trim_js(texto or ""), MAX_TEXTO_PERRO_IA) or None


def construir_solicitud_ia(t: RespuestasTest, top: list[Puntuado]) -> SolicitudIA:
    """Solo respuestas del test y atributos del perro: nada de identidad ni ubicación (RNF-09)."""
    adoptante: dict[str, Any] = {
        "ritmo": ETIQUETA["ritmo"][t["ritmo"]],
        "dedicacion": ETIQUETA["dedicacion"][t["dedicacion"]],
        "vivienda": t["vivienda"],
        "horas_solo": t["horasSolo"],
        "acepta_necesidades": t["aceptaNecesidades"],
        "experiencia": ETIQUETA["experiencia"][t["experiencia"]],
    }
    if t.get("comentario"):
        adoptante["comentario"] = t["comentario"]
    candidatos = []
    for i, r in enumerate(top):
        candidato: dict[str, Any] = {
            # Ids cortos ("1", "2"...): menos tokens y la IA nunca ve los identificadores reales.
            "id": str(i + 1),
            "nombre": r.perro["nombre"],
            "edad": r.grupo_edad,
            "tamano": r.perro["tamano"],
            "pelaje": r.perro["pelaje"],
            "necesidades_especiales": r.necesidades_n == 1,
            "cuidados_al_dia": r.cuidados_n == -1,
            "dias_publicado": r.dias_publicado,
        }
        descripcion = " | ".join(
            x for x in (_recortar(r.perro.get("descripcion")), _recortar(r.perro["caracteristicas"])) if x
        )
        if descripcion:
            candidato["descripcion"] = descripcion
        candidatos.append(candidato)
    return {"adoptante": adoptante, "candidatos": candidatos}


def _a_recomendacion(r: Puntuado, por_que_encaja: str, lo_que_debes_saber: str) -> dict[str, Any]:
    p = r.perro
    return {
        "perro": {
            "idPerro": p["idPerro"],
            "nombre": p["nombre"],
            "fechaNacimiento": p["fechaNacimiento"],
            "tamano": p["tamano"],
            "sexo": p["sexo"],
            "estado": "disponible",
            "fotoPrincipal": p["fotoPrincipal"],
        },
        "porQueEncaja": por_que_encaja,
        "loQueDebesSaber": lo_que_debes_saber,
    }


def respaldo(t: RespuestasTest, top: list[Puntuado]) -> list[dict[str, Any]]:
    """Respaldo: los primeros por afinidad con plantillas (RN-50)."""
    return [_a_recomendacion(r, texto_por_que(t, r), texto_saber(r)) for r in top[:MAX_RECOMENDADOS]]


async def _pedir_ia(deps: DepsRecomendar, t: RespuestasTest, top: list[Puntuado]) -> list[dict[str, Any]] | None:
    ia = deps.ia
    log = deps.log or (lambda *_args, **_kw: None)
    if not ia:
        return None
    restante = deps.tiempo_restante_ms() if deps.tiempo_restante_ms else float("inf")
    timeout_ms = min(TIMEOUT_IA_MS, restante - MARGEN_MS)
    if timeout_ms < MIN_UTIL_MS:
        log("ia omitida: queda poco tiempo", {"restante": restante})
        return None
    if deps.reservar_llamada:
        try:
            reservada = await deps.reservar_llamada()
        except Exception:
            reservada = False
        if not reservada:
            log("ia omitida: tope mensual alcanzado")
            return None
    solicitud = construir_solicitud_ia(t, top)
    try:
        # Aunque el adaptador no respete el plazo, se responde a tiempo.
        respuesta = await asyncio.wait_for(ia.recomendar(solicitud, int(timeout_ms)), timeout_ms / 1000)
        esperados = min(MAX_RECOMENDADOS, len(top))
        elegidos = validar_respuesta_ia(respuesta, {c["id"] for c in solicitud["candidatos"]}, esperados)
        if not elegidos:
            log("respuesta de la IA no válida")  # RN-50: se descarta
            return None
        return [
            _a_recomendacion(top[int(e["id"]) - 1], e["por_que"].strip(), e["lo_que_debes_saber"].strip())
            for e in elegidos
        ]
    except Exception as error:
        mensaje = "tiempo de la IA agotado" if isinstance(error, TimeoutError) else str(error)
        log("la IA falló", {"error": f"Error: {mensaje}"})
        return None


async def generar_recomendaciones(deps: DepsRecomendar, test: RespuestasTest, id_usuario: str) -> dict[str, Any]:
    perros = await deps.candidatos(
        {
            "excluirPublicador": id_usuario,
            "excluirCachorros": test["horasSolo"] == "mas_8",
            "excluirNecesidadesEspeciales": not test["aceptaNecesidades"],
        }
    )
    ahora = deps.ahora() if deps.ahora else datetime.now(UTC)
    top = preseleccionar(test, perros, ahora)
    if not top:
        return {"recomendaciones": [], "fuente": "respaldo", "mensaje": MSG_SIN_CANDIDATOS}
    por_ia = await _pedir_ia(deps, test, top)
    if por_ia:
        return {"recomendaciones": por_ia, "fuente": "ia"}
    return {"recomendaciones": respaldo(test, top), "fuente": "respaldo"}
