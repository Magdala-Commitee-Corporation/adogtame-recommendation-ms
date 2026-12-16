import type { Identidad } from "@adogtame/shared";
import type { ServicioIA, SolicitudIA } from "@adogtame/shared/ai";
import { entornoConIdentidad } from "@adogtame/shared/testing";
import type { AlmacenTest, TestGuardado } from "../src/almacen.js";
import { createApp } from "../src/app.js";
import type { RespuestasTest } from "../src/dominio.js";
import type { DepsRecomendar } from "../src/recomendar.js";
import type { PerroCandidatoRec } from "../src/tipos.js";

export const AHORA = new Date("2026-12-15T12:00:00Z");

const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
export const ID_USUARIO = uuid(1);
export const ID_PERSONA = uuid(2);

export const miembro = (n = 1): Identidad => ({ idUsuario: uuid(n * 10), rol: "MIEMBRO", idPersona: uuid(n * 10 + 1), idRefugio: null });
export const yo: Identidad = { idUsuario: ID_USUARIO, rol: "MIEMBRO", idPersona: ID_PERSONA, idRefugio: null };
export const admin: Identidad = { idUsuario: uuid(99), rol: "ADMINISTRADOR", idPersona: uuid(98), idRefugio: null };
export const refugio: Identidad = { idUsuario: uuid(50), rol: "REFUGIO", idPersona: null, idRefugio: uuid(51) };

export const testValido = (extra: Partial<RespuestasTest> = {}): RespuestasTest => ({
  ritmo: 0,
  dedicacion: 0,
  vivienda: "casa_con_patio",
  horasSolo: "entre_4_8",
  aceptaNecesidades: true,
  experiencia: 0,
  ...extra,
});

let contador = 100;
/** Perro con valores neutros (adulto mediano de pelaje mediano, al día, publicado hoy). */
export const perro = (extra: Partial<PerroCandidatoRec> = {}): PerroCandidatoRec => {
  const n = contador++;
  return {
    idPerro: uuid(n),
    nombre: `Perro${n}`,
    fechaNacimiento: "2022-12-15", // 4 años: adulto
    tamano: "mediano",
    pesoKg: 15,
    pelaje: "mediano",
    sexo: "macho",
    razaNombre: "Mestizo",
    colorNombre: "Café",
    vacunasAlDia: true,
    esterilizado: true,
    caracteristicas: null,
    necesidadesEspeciales: null,
    fechaPublicacion: "2026-12-15T12:00:00Z",
    fotoPrincipal: null,
    ...extra,
  };
};

export const crearAlmacenMemoria = () => {
  const items = new Map<string, TestGuardado>();
  const cuota = new Map<string, number>();
  const almacen: AlmacenTest = {
    // Como DynamoDB: el elemento trae las claves de la tabla además de los datos.
    obtener: async (id) => {
      const t = items.get(id);
      return t && ({ pk: `PERSONA#${id}`, sk: "TEST", ...t } as TestGuardado);
    },
    guardar: async (id, t) => void items.set(id, { ...t }),
    eliminar: async (id) => void items.delete(id),
    eliminarPorUsuario: async (idUsuario, fecha) => {
      let n = 0;
      for (const [k, v] of items) {
        if (v.idUsuario === idUsuario && Date.parse(v.actualizadoEn) <= Date.parse(fecha)) {
          items.delete(k);
          n++;
        }
      }
      return n;
    },
    reservarLlamadaIA: async (mes, tope) => {
      const n = cuota.get(mes) ?? 0;
      if (n >= tope) return false;
      cuota.set(mes, n + 1);
      return true;
    },
  };
  return { almacen, items, cuota };
};

/** IA falsa: registra las solicitudes y responde lo que se le programe. */
export const iaFalsa = (responder: (s: SolicitudIA) => unknown | Promise<unknown>) => {
  const solicitudes: SolicitudIA[] = [];
  const ia: ServicioIA = {
    recomendar: async (s) => {
      solicitudes.push(s);
      return (await responder(s)) as never;
    },
  };
  return { ia, solicitudes };
};

/** Respuesta válida: los primeros `n` candidatos, con textos de la IA. */
export const respuestaValida = (s: SolicitudIA, n = Math.min(6, s.candidatos.length)) => ({
  perros: s.candidatos.slice(0, n).map((c) => ({ id: c.id, por_que: `IA: ${c.nombre} encaja`, lo_que_debes_saber: `IA: ${c.nombre} pide paciencia` })),
});

export interface OpcionesApp {
  perros?: PerroCandidatoRec[];
  /** Sustituye a `Dogs` (por ejemplo, para simular que no responde). */
  candidatos?: DepsRecomendar["candidatos"];
  ia?: ServicioIA;
  tiempoRestanteMs?: () => number;
  topeIaMes?: number;
}

export const crearAppDePrueba = (op: OpcionesApp = {}) => {
  const { almacen, items, cuota } = crearAlmacenMemoria();
  const llamadasDogs: unknown[] = [];
  const recomendar: DepsRecomendar = {
    candidatos:
      op.candidatos ??
      (async (args) => {
        llamadasDogs.push(args);
        return op.perros ?? [];
      }),
    ia: op.ia,
    tiempoRestanteMs: op.tiempoRestanteMs,
    ahora: () => AHORA,
  };
  const app = createApp({ almacen, recomendar, stage: "test", topeIaMes: op.topeIaMes });
  const llamar = (metodo: string, ruta: string, cuerpo?: unknown, ident: Identidad | null = yo) =>
    app.request(
      ruta,
      { method: metodo, ...(cuerpo === undefined ? {} : { body: JSON.stringify(cuerpo), headers: { "content-type": "application/json" } }) },
      entornoConIdentidad(ident),
    );
  return { app, llamar, almacen, items, cuota, llamadasDogs };
};
