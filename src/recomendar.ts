/**
 * Flujo F8 (adog_MS.md §8): candidatos de `Dogs` -> exclusiones y afinidad -> 20 mejores -> IA elige 6
 * -> validación -> respaldo con plantillas. La lista nunca se guarda (RN-47).
 */
import type { PerroCandidato } from "@adogtame/shared";
import type { CandidatoIA, ServicioIA, SolicitudIA } from "@adogtame/shared/ai";
import { validarRespuestaIA } from "./ia.js";
import {
  MAX_RECOMENDADOS,
  MAX_TEXTO_PERRO_IA,
  MSG_SIN_CANDIDATOS,
  type Puntuado,
  type RespuestasTest,
  preseleccionar,
  textoPorQue,
  textoSaber,
} from "./dominio.js";
import type { Recomendacion, RespuestaRecomendaciones } from "./tipos.js";

export const TIMEOUT_IA_MS = 20_000; // RNF-02
export const MARGEN_MS = 2_000; // para responder antes de que API Gateway corte
const MIN_UTIL_MS = 1_000;

export interface ArgsCandidatos {
  excluirPublicador: string;
  excluirCachorros: boolean;
  excluirNecesidadesEspeciales: boolean;
}

export interface DepsRecomendar {
  candidatos: (args: ArgsCandidatos) => Promise<PerroCandidato[]>;
  /** Sin servicio (clave vacía) se usa directamente el respaldo. */
  ia?: ServicioIA;
  /** Reserva una llamada del tope mensual (RNF-18). Sin función, no hay tope. */
  reservarLlamada?: () => Promise<boolean>;
  /** Milisegundos que le quedan a la petición (Lambda). */
  tiempoRestanteMs?: () => number;
  ahora?: () => Date;
  log?: (evento: string, datos?: Record<string, unknown>) => void;
}

const recortar = (texto: string | null | undefined) => (texto ?? "").trim().slice(0, MAX_TEXTO_PERRO_IA) || undefined;

const ETIQUETA = { ritmo: { "-1": "tranquilo", "0": "moderado", "1": "activo" }, dedicacion: { "-1": "poco", "0": "normal", "1": "mucho" }, experiencia: { "-1": "primera_vez", "0": "ha_tenido", "1": "mucha_experiencia" } } as const;

/** Solo respuestas del test y atributos del perro: nada de identidad ni ubicación (RNF-09). */
export const construirSolicitudIA = (t: RespuestasTest, top: Puntuado[]): SolicitudIA => ({
  adoptante: {
    ritmo: ETIQUETA.ritmo[String(t.ritmo) as "0"],
    dedicacion: ETIQUETA.dedicacion[String(t.dedicacion) as "0"],
    vivienda: t.vivienda,
    horas_solo: t.horasSolo,
    acepta_necesidades: t.aceptaNecesidades,
    experiencia: ETIQUETA.experiencia[String(t.experiencia) as "0"],
    ...(t.comentario ? { comentario: t.comentario } : {}),
  },
  // Ids cortos ("1", "2"...): menos tokens y la IA nunca ve los identificadores reales.
  candidatos: top.map(
    (r, i): CandidatoIA => ({
      id: String(i + 1),
      nombre: r.perro.nombre,
      edad: r.grupoEdad,
      tamano: r.perro.tamano,
      pelaje: r.perro.pelaje,
      necesidades_especiales: r.necesidadesN === 1,
      cuidados_al_dia: r.cuidadosN === -1,
      dias_publicado: r.diasPublicado,
      descripcion: [recortar(r.perro.descripcion), recortar(r.perro.caracteristicas)].filter(Boolean).join(" | ") || undefined,
    }),
  ),
});

const aRecomendacion = (r: Puntuado, porQueEncaja: string, loQueDebesSaber: string): Recomendacion => ({
  perro: {
    idPerro: r.perro.idPerro,
    nombre: r.perro.nombre,
    fechaNacimiento: r.perro.fechaNacimiento,
    tamano: r.perro.tamano,
    sexo: r.perro.sexo,
    estado: "disponible",
    fotoPrincipal: r.perro.fotoPrincipal,
  },
  porQueEncaja,
  loQueDebesSaber,
});

/** Respaldo: los primeros por afinidad con plantillas (RN-50). */
export const respaldo = (t: RespuestasTest, top: Puntuado[]): Recomendacion[] =>
  top.slice(0, MAX_RECOMENDADOS).map((r) => aRecomendacion(r, textoPorQue(t, r), textoSaber(r)));

/** Espera a la IA como máximo `ms`: aunque el adaptador no respete el plazo, se responde a tiempo. */
const conPlazo = <T>(promesa: Promise<T>, ms: number) =>
  new Promise<T>((resolver, rechazar) => {
    const reloj = setTimeout(() => rechazar(new Error("tiempo de la IA agotado")), ms);
    promesa.then(resolver, rechazar).finally(() => clearTimeout(reloj));
  });

const pedirIA = async (deps: DepsRecomendar, t: RespuestasTest, top: Puntuado[]): Promise<Recomendacion[] | null> => {
  const { ia, log = () => {} } = deps;
  if (!ia) return null;
  const restante = deps.tiempoRestanteMs?.() ?? Infinity;
  const timeoutMs = Math.min(TIMEOUT_IA_MS, restante - MARGEN_MS);
  if (timeoutMs < MIN_UTIL_MS) {
    log("ia omitida: queda poco tiempo", { restante });
    return null;
  }
  if (deps.reservarLlamada && !(await deps.reservarLlamada().catch(() => false))) {
    log("ia omitida: tope mensual alcanzado");
    return null;
  }
  const solicitud = construirSolicitudIA(t, top);
  try {
    const respuesta = await conPlazo(ia.recomendar(solicitud, { timeoutMs }), timeoutMs);
    const esperados = Math.min(MAX_RECOMENDADOS, top.length);
    const elegidos = validarRespuestaIA(respuesta, new Set(solicitud.candidatos.map((c) => c.id)), esperados);
    if (!elegidos) {
      log("respuesta de la IA no válida"); // RN-50: se descarta
      return null;
    }
    return elegidos.map((e) => aRecomendacion(top[Number(e.id) - 1]!, e.por_que.trim(), e.lo_que_debes_saber.trim()));
  } catch (error) {
    log("la IA falló", { error: String(error) });
    return null;
  }
};

export const generarRecomendaciones = async (
  deps: DepsRecomendar,
  test: RespuestasTest,
  idUsuario: string,
): Promise<RespuestaRecomendaciones> => {
  const perros = await deps.candidatos({
    excluirPublicador: idUsuario,
    excluirCachorros: test.horasSolo === "mas_8",
    excluirNecesidadesEspeciales: !test.aceptaNecesidades,
  });
  const top = preseleccionar(test, perros, (deps.ahora ?? (() => new Date()))());
  if (top.length === 0) return { recomendaciones: [], fuente: "respaldo", mensaje: MSG_SIN_CANDIDATOS };
  const porIA = await pedirIA(deps, test, top);
  return porIA ? { recomendaciones: porIA, fuente: "ia" } : { recomendaciones: respaldo(test, top), fuente: "respaldo" };
};
