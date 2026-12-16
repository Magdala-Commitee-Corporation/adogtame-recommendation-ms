/**
 * Dominio puro del módulo de recomendación (adog_REC.md §4 a §8): el test, los rasgos del perro,
 * las exclusiones, la fórmula de afinidad, la preselección y los textos de respaldo.
 * Sin entrada/salida: todo se prueba con datos fijos.
 */
import { sanitizarTexto } from "@adogtame/shared";
import { z } from "zod";
import type { PerroCandidatoRec } from "./tipos.js";

export const VIVIENDAS = ["departamento", "casa_sin_patio", "casa_con_patio"] as const;
export const HORAS_SOLO = ["menos_4", "entre_4_8", "mas_8"] as const;
export const MAX_COMENTARIO = 150;
export const MAX_PRESELECCION = 20; // RN-51
export const MAX_RECOMENDADOS = 6;
export const MAX_POR_QUE = 200; // RN-49
export const MAX_SABER = 160;
export const MAX_TEXTO_PERRO_IA = 300; // adog_REC.md §5

export const MSG_FALTAN_RESPUESTAS = "Responde todas las preguntas obligatorias."; // MSG-REC-06
export const MSG_COMENTARIO_LARGO = "El comentario admite hasta 150 caracteres."; // MSG-REC-07
export const MSG_SIN_CANDIDATOS =
  "Por ahora no hay perros que cumplan tus condiciones. Realiza el test nuevamente o explora el listado de perros."; // MSG-REC-03

const escala = z.union([z.literal(-1), z.literal(0), z.literal(1)], { error: MSG_FALTAN_RESPUESTAS });

/** Las 7 respuestas del test (adog_REC.md §4), con los nombres que usa la web. */
export const testSchema = z.object({
  ritmo: escala,
  dedicacion: escala,
  vivienda: z.enum(VIVIENDAS, { error: MSG_FALTAN_RESPUESTAS }),
  horasSolo: z.enum(HORAS_SOLO, { error: MSG_FALTAN_RESPUESTAS }),
  aceptaNecesidades: z.boolean({ error: MSG_FALTAN_RESPUESTAS }),
  experiencia: escala,
  comentario: z
    .string({ error: MSG_COMENTARIO_LARGO })
    .max(MAX_COMENTARIO, MSG_COMENTARIO_LARGO)
    .nullish()
    .transform((v) => sanitizarTexto(v ?? "").slice(0, MAX_COMENTARIO) || undefined),
});
export type RespuestasTest = Omit<z.output<typeof testSchema>, "comentario"> & { comentario?: string };

// ---------- Rasgos del perro (§5) ----------

export type GrupoEdad = "cachorro" | "joven" | "adulto" | "senior";

export interface Rasgos {
  perro: PerroCandidatoRec;
  grupoEdad: GrupoEdad;
  edadN: number;
  esCachorro: boolean;
  tamanoN: number;
  pelajeN: number;
  necesidadesN: 0 | 1;
  cuidadosN: -1 | 1;
  espera: number;
  diasPublicado: number;
}

const MS_DIA = 86_400_000;

/** Fecha de nacimiento más `anios` años (UTC, a las 00:00). */
const cumple = (fechaNacimiento: string, anios: number) => {
  const n = new Date(`${fechaNacimiento}T00:00:00Z`);
  return new Date(Date.UTC(n.getUTCFullYear() + anios, n.getUTCMonth(), n.getUTCDate()));
};

/** Cachorro (< 1 año), joven (1 a < 3), adulto (3 a 8) y senior (> 8). */
const edadDe = (fechaNacimiento: string, instante: Date): { grupoEdad: GrupoEdad; edadN: number } => {
  const ahora = new Date(Date.UTC(instante.getUTCFullYear(), instante.getUTCMonth(), instante.getUTCDate())); // por día
  if (ahora < cumple(fechaNacimiento, 1)) return { grupoEdad: "cachorro", edadN: 1 };
  if (ahora < cumple(fechaNacimiento, 3)) return { grupoEdad: "joven", edadN: 0.5 };
  if (ahora <= cumple(fechaNacimiento, 8)) return { grupoEdad: "adulto", edadN: -0.5 };
  return { grupoEdad: "senior", edadN: -1 };
};

const TAMANO_N = { pequeno: -1, mediano: 0, grande: 1 } as const;
const PELAJE_N = { corto: -1, mediano: 0, largo: 1 } as const;

export const rasgosDe = (perro: PerroCandidatoRec, ahora: Date): Rasgos => {
  const { grupoEdad, edadN } = edadDe(perro.fechaNacimiento, ahora);
  const diasPublicado = Math.max(0, Math.floor((ahora.getTime() - Date.parse(perro.fechaPublicacion)) / MS_DIA));
  return {
    perro,
    grupoEdad,
    edadN,
    esCachorro: grupoEdad === "cachorro",
    tamanoN: TAMANO_N[perro.tamano],
    pelajeN: PELAJE_N[perro.pelaje],
    necesidadesN: perro.necesidadesEspeciales?.trim() ? 1 : 0,
    cuidadosN: perro.esterilizado && perro.vacunasAlDia ? -1 : 1,
    espera: Math.min(1, diasPublicado / 180),
    diasPublicado,
  };
};

// ---------- Exclusiones y afinidad (§6) ----------

/** Pesos y penalizaciones iniciales, ajustables en el código (RN-46). */
export const PESOS = { ritmo: 1.0, dedicacion: 0.7, experiencia: 0.5, espera: 0.3, deptoGrande: -1.5, sinPatioGrande: -0.5 } as const;

export const estaExcluido = (t: RespuestasTest, r: Rasgos) =>
  (t.horasSolo === "mas_8" && r.esCachorro) || (!t.aceptaNecesidades && r.necesidadesN === 1);

const penalizacionVivienda = (t: RespuestasTest, r: Rasgos) => {
  if (r.perro.tamano !== "grande") return 0; // RN-44: penaliza, no excluye
  if (t.vivienda === "departamento") return PESOS.deptoGrande;
  if (t.vivienda === "casa_sin_patio") return PESOS.sinPatioGrande;
  return 0;
};

export const afinidad = (t: RespuestasTest, r: Rasgos) =>
  PESOS.ritmo * t.ritmo * (r.edadN + 0.5 * r.tamanoN) +
  (PESOS.dedicacion * t.dedicacion * (r.necesidadesN + r.cuidadosN + r.pelajeN)) / 3 +
  (PESOS.experiencia * t.experiencia * (r.necesidadesN + r.tamanoN)) / 2 +
  PESOS.espera * r.espera +
  penalizacionVivienda(t, r);

export interface Puntuado extends Rasgos {
  puntaje: number;
}

/** Filtra, puntúa y ordena (a igual puntaje, el publicado hace más tiempo primero, RN-45). */
export const preseleccionar = (t: RespuestasTest, perros: PerroCandidatoRec[], ahora: Date, tope = MAX_PRESELECCION): Puntuado[] =>
  perros
    .map((p) => rasgosDe(p, ahora))
    .filter((r) => !estaExcluido(t, r))
    .map((r) => ({ ...r, puntaje: afinidad(t, r) }))
    .sort(
      (a, b) =>
        b.puntaje - a.puntaje ||
        Date.parse(a.perro.fechaPublicacion) - Date.parse(b.perro.fechaPublicacion) ||
        a.perro.idPerro.localeCompare(b.perro.idPerro),
    )
    .slice(0, tope);

// ---------- Respaldo con plantillas (§8) ----------

export const textoPorQue = (t: RespuestasTest, r: Rasgos): string => {
  const joven = r.grupoEdad === "cachorro" || r.grupoEdad === "joven";
  if (t.ritmo === 1 && joven) return "Tiene energía para acompañar tu ritmo activo.";
  if (t.ritmo === -1 && !joven) return "Es de carácter tranquilo, ideal para tu vida en casa.";
  if (r.espera === 1) return "Lleva mucho tiempo esperando un hogar.";
  return "Se ajusta a tu espacio y al tiempo que puedes dedicarle.";
};

export const textoSaber = (r: Rasgos): string => {
  if (r.necesidadesN === 1) return "Tiene necesidades especiales; pregunta al publicador qué cuidados y costos implica.";
  if (r.esCachorro) return "Es cachorro: necesitará entrenamiento, paciencia y varias salidas al día.";
  if (r.perro.tamano === "grande") return "Es grande: necesita espacio y paseos diarios.";
  if (r.grupoEdad === "senior") return "Es senior: conviene prever controles veterinarios más frecuentes.";
  if (r.cuidadosN === 1) return "Tiene cuidados pendientes (esterilización o vacunas) que deberás cubrir.";
  if (r.perro.pelaje === "largo") return "Su pelaje largo necesita cepillado frecuente.";
  return "Todo perro necesita unas semanas para adaptarse a un hogar nuevo.";
};
