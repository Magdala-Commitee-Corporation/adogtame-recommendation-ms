/**
 * API HTTP del servicio `Recommendation` (adog_MS.md §6.3). Hono en una sola Lambda; la identidad llega
 * del autorizador de sesión, nunca del cliente. El mismo app corre en las pruebas con `app.request()`.
 */
import {
  type EntornoIdentidad,
  ApiError,
  crearApp,
  detallesDeZod,
  exigirIdentidad,
  noEncontrado,
  requiereAdoptante,
  sinPermiso,
  validacion,
} from "@adogtame/shared";
import type { LambdaContext } from "hono/aws-lambda";
import type { AlmacenTest, TestGuardado } from "./almacen.js";
import { MSG_FALTAN_RESPUESTAS, type RespuestasTest, testSchema } from "./dominio.js";
import { type DepsRecomendar, generarRecomendaciones } from "./recomendar.js";

export interface AppDeps {
  almacen: AlmacenTest;
  /** Candidatos de `Dogs`, la IA y el tope; ver `DepsRecomendar`. */
  recomendar: DepsRecomendar;
  stage?: string;
  /** Tope de llamadas a la IA por mes (RNF-18). */
  topeIaMes?: number;
}

type Env = EntornoIdentidad & { Bindings: { lambdaContext?: LambdaContext } };

/** Quita lo que no son respuestas del test: claves de la tabla, `idUsuario` y la fecha. */
const soloRespuestas = ({ ritmo, dedicacion, vivienda, horasSolo, aceptaNecesidades, experiencia, comentario }: TestGuardado): RespuestasTest => ({
  ritmo, dedicacion, vivienda, horasSolo, aceptaNecesidades, experiencia, ...(comentario ? { comentario } : {}),
});

const leerJson = async (c: { req: { json: () => Promise<unknown> } }) => {
  try {
    return await c.req.json();
  } catch {
    throw new ApiError(400, "VALIDACION", "El cuerpo de la petición debe ser JSON.");
  }
};

export const createApp = (deps: AppDeps) => {
  const app = crearApp<Env>("recommendation");

  app.get("/health", (c) => c.json({ service: "recommendation", stage: deps.stage ?? "unknown", status: "ok" }));

  // Solo adoptantes (MIEMBRO, RESCATISTA, ADMINISTRADOR); el refugio recibe 403 (RN-42).
  const adoptante = requiereAdoptante<Env>();
  /** La clave del test es el `idPersona` de la identidad; un adoptante sin perfil no puede tener test. */
  const idPersonaDe = (c: Parameters<typeof exigirIdentidad>[0]) => {
    const { idPersona } = exigirIdentidad(c);
    if (!idPersona) throw sinPermiso();
    return idPersona;
  };

  // Solo el propio test: la ruta no recibe ningún identificador (RN-41).
  app.get("/test", adoptante, async (c) => {
    const guardado = await deps.almacen.obtener(idPersonaDe(c));
    if (!guardado) throw noEncontrado("Aún no has realizado el test.");
    return c.json(soloRespuestas(guardado));
  });

  app.put("/test", adoptante, async (c) => {
    const idPersona = idPersonaDe(c);
    const r = testSchema.safeParse(await leerJson(c));
    if (!r.success) {
      const detalles = detallesDeZod(r.error);
      const mensaje = detalles.find((d) => d.campo === "comentario")?.mensaje ?? MSG_FALTAN_RESPUESTAS;
      throw validacion(mensaje, detalles);
    }
    // Reemplaza el test anterior (RN-40). Las respuestas se guardan tal cual, sin perfil calculado (RN-39).
    await deps.almacen.guardar(idPersona, {
      ...r.data,
      idUsuario: exigirIdentidad(c).idUsuario,
      actualizadoEn: new Date().toISOString(),
    });
    return c.body(null, 204);
  });

  app.delete("/test", adoptante, async (c) => {
    await deps.almacen.eliminar(idPersonaDe(c)); // definitivo (RN-53)
    return c.body(null, 204);
  });

  app.get("/recommendations", adoptante, async (c) => {
    const ident = exigirIdentidad(c);
    const guardado = await deps.almacen.obtener(idPersonaDe(c));
    if (!guardado) throw noEncontrado("Realiza el test para recibir recomendaciones.");
    const test = soloRespuestas(guardado);
    const tiempo = c.env?.lambdaContext?.getRemainingTimeInMillis;
    const resultado = await generarRecomendaciones(
      {
        ...deps.recomendar,
        tiempoRestanteMs: tiempo ? () => c.env.lambdaContext!.getRemainingTimeInMillis() : deps.recomendar.tiempoRestanteMs,
        reservarLlamada: deps.recomendar.ia
          ? () => deps.almacen.reservarLlamadaIA(new Date().toISOString().slice(0, 7), deps.topeIaMes ?? 1500)
          : undefined,
      },
      test,
      ident.idUsuario,
    );
    return c.json(resultado);
  });

  return app;
};
