import { crearClienteInterno } from "@adogtame/shared/internal";
import { crearLogger } from "@adogtame/shared";
import { handle } from "hono/aws-lambda";
import { Resource } from "sst";
import { crearAlmacenDynamo } from "../almacen.js";
import { createApp } from "../app.js";
import { crearGemini } from "../ia.js";

const log = crearLogger("recommendation");
const dogs = crearClienteInterno("dogs", { llamante: "recommendation" });
// Clave vacía: sin IA, siempre el respaldo con plantillas.
const apiKey = Resource.GeminiApiKey.value.trim();

export const handler = handle(
  createApp({
    almacen: crearAlmacenDynamo(process.env.RECOMMENDATION_TABLE!),
    stage: process.env.STAGE,
    topeIaMes: Number(process.env.GEMINI_MAX_CALLS_MONTH) || undefined,
    recomendar: {
      candidatos: async (args) => (await dogs.llamar("candidatos", args)).perros,
      ia: apiKey ? crearGemini({ apiKey, modelo: process.env.GEMINI_MODEL || undefined }) : undefined,
      log: (evento, datos) => log.warn(evento, datos),
    },
  }),
);
