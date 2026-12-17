/**
 * Recommendation en local, sin AWS: almacén real (`src/almacen.ts`) sobre DynamoDB Local (docker compose up -d).
 *   npx tsx local-run.ts               aislado: perros de ejemplo (API client)
 *   npx tsx local-run.ts --conectado   con los otros tres servicios encendidos y la sesión real (web local)
 * Sin GEMINI_API_KEY responde con las plantillas de respaldo;
 * con ella llama a la IA real.
 * Aislado, la sesión se simula con `x-demo-usuario: ana | luis | refugio`; sin la cabecera, visitante.
 */
import { createServer } from "node:http";
import { setTimeout as esperar } from "node:timers/promises";
import { CreateTableCommand, DynamoDBClient, ListTablesCommand, ResourceInUseException, waitUntilTableExists } from "@aws-sdk/client-dynamodb";
import { DynamoDBDocumentClient } from "@aws-sdk/lib-dynamodb";
import type { Identidad } from "@adogtame/shared";
import type { Servicio } from "@adogtame/shared/contracts";
import { crearConsumidorEventos } from "@adogtame/shared/events";
import { crearClienteInterno, type RespuestaInterna } from "@adogtame/shared/internal";
import { entornoConIdentidad } from "@adogtame/shared/testing";
import type { SQSEvent } from "aws-lambda";
import { crearAlmacenDynamo } from "./src/almacen.js";
import { createApp } from "./src/app.js";
import { manejadoresDeEventos } from "./src/eventos.js";
import { crearGemini } from "./src/ia.js";
import { miembro, perro, refugio } from "./test/helpers.js";

const PUERTO = Number(process.env.PORT ?? 3004);
const TABLA = "recommendation-local";
const usuarios: Record<string, Identidad> = { ana: miembro(1), luis: miembro(2), refugio };

// Cliente fijo a la base local, con credenciales falsas: nunca llega a AWS aunque haya un perfil configurado.
const endpoint = process.env.DYNAMODB_LOCAL ?? "http://localhost:8000";
if (!["localhost", "127.0.0.1"].includes(new URL(endpoint).hostname)) throw new Error(`Solo se admite una base local: ${endpoint}`);
const dynamo = new DynamoDBClient({ endpoint, region: "us-east-1", credentials: { accessKeyId: "local", secretAccessKey: "local" }, maxAttempts: 1 });
const doc = DynamoDBDocumentClient.from(dynamo, { marshallOptions: { removeUndefinedValues: true } });

/** Espera al contenedor y crea la tabla si no existe. Repite la de `sst.config.ts`: si cambia allí, cambia aquí. */
const prepararTabla = async () => {
  for (let intento = 1; ; intento++) {
    try {
      await dynamo.send(new ListTablesCommand({}));
      break;
    } catch (error) {
      if (intento === 15) throw new Error(`DynamoDB Local no responde en ${endpoint}. Ejecuta: docker compose up -d`, { cause: error });
      await esperar(1000);
    }
  }
  const clave = (hash: string, range?: string) => [
    { AttributeName: hash, KeyType: "HASH" as const },
    ...(range ? [{ AttributeName: range, KeyType: "RANGE" as const }] : []),
  ];
  const indices: Record<string, [string, string?]> = { PorUsuario: ["idUsuario"] };
  const atributos = new Set(["pk", "sk", ...Object.values(indices).flat().filter((a) => a !== undefined)]);
  try {
    await dynamo.send(
      new CreateTableCommand({
        TableName: TABLA,
        BillingMode: "PAY_PER_REQUEST",
        AttributeDefinitions: [...atributos].map((AttributeName) => ({ AttributeName, AttributeType: "S" as const })),
        KeySchema: clave("pk", "sk"),
        GlobalSecondaryIndexes: Object.entries(indices).map(([IndexName, [hash, range]]) => ({
          IndexName,
          KeySchema: clave(hash, range),
          Projection: { ProjectionType: "ALL" as const },
        })),
      }),
    );
    await waitUntilTableExists({ client: dynamo, maxWaitTime: 30 }, { TableName: TABLA });
  } catch (error) {
    if (!(error instanceof ResourceInUseException)) throw error; // ya existía: se conservan sus datos
  }
};
await prepararTabla();

/** Fecha de hace `dias` días (AAAA-MM-DD), para que las edades no envejezcan. */
const hace = (dias: number) => new Date(Date.now() - dias * 86_400_000).toISOString().slice(0, 10);
const publicado = (dias: number) => new Date(Date.now() - dias * 86_400_000).toISOString();
const perros = [
  perro({ nombre: "Luna", tamano: "pequeno", pelaje: "corto", fechaNacimiento: hace(1500), fechaPublicacion: publicado(200), descripcion: "Tranquila, convive con gatos." }),
  perro({ nombre: "Rocky", tamano: "grande", fechaNacimiento: hace(600), fechaPublicacion: publicado(30), descripcion: "Muy activo, le encanta correr." }),
  perro({ nombre: "Nube", tamano: "pequeno", pelaje: "largo", fechaNacimiento: hace(120), fechaPublicacion: publicado(10) }),
  perro({ nombre: "Toby", fechaNacimiento: hace(3600), fechaPublicacion: publicado(300), descripcion: "Senior cariñoso." }),
  perro({ nombre: "Kira", fechaNacimiento: hace(800), fechaPublicacion: publicado(60), vacunasAlDia: false }),
  perro({ nombre: "Max", tamano: "grande", pelaje: "largo", fechaNacimiento: hace(1800), fechaPublicacion: publicado(90) }),
  perro({ nombre: "Canela", fechaNacimiento: hace(1200), fechaPublicacion: publicado(5), necesidadesEspeciales: "Medicación diaria" }),
  perro({ nombre: "Simba", tamano: "pequeno", fechaNacimiento: hace(500), fechaPublicacion: publicado(45) }),
];

// ---------- Conexión con los demás `local-run.ts` (solo con --conectado) ----------

const CONECTADO = process.argv.includes("--conectado");
const PUERTOS: Record<Servicio, number> = { auth: 3001, dogs: 3002, requests: 3003, recommendation: 3004 };
const enviar = async (servicio: Servicio, ruta: string, cuerpo: unknown, signal?: AbortSignal) => {
  const r = await fetch(`http://127.0.0.1:${PUERTOS[servicio]}${ruta}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(cuerpo),
    signal,
  });
  if (!r.ok) throw new Error(`${servicio} respondió ${r.status}`);
  return r.json();
};
/** El mismo cliente interno de producción; solo cambia la invocación de Lambda por HTTP local. */
const clienteDe = <S extends Servicio>(servicio: S) =>
  crearClienteInterno(servicio, {
    llamante: "recommendation",
    funcion: () => servicio,
    invocar: (_, carga, signal) => enviar(servicio, "/_local/interno", carga, signal) as Promise<RespuestaInterna>,
  });
/** Con --conectado, la sesión real: la cookie se valida en Auth, como hace el autorizador. */
const identidadDe = async (h: Headers): Promise<Identidad | null> => {
  if (!CONECTADO) return usuarios[h.get("x-demo-usuario") ?? ""] ?? null;
  const token = h.get("cookie")?.match(/(?:^|;\s*)adog_sesion=([^;]+)/)?.[1];
  return token ? (await clienteDe("auth").llamar("validarSesion", { token })).identidad : null;
};

// ---------- Servicio ----------

const apiKey = process.env.GEMINI_API_KEY?.trim();
const almacen = crearAlmacenDynamo(TABLA, doc);
const app = createApp({
  almacen,
  stage: "local",
  recomendar: {
    // Las exclusiones del test también las aplica el servicio (`preseleccionar`).
    candidatos: async (args) => (CONECTADO ? (await clienteDe("dogs").llamar("candidatos", args)).perros : perros),
    ia: apiKey ? crearGemini({ apiKey, modelo: process.env.GEMINI_MODEL || undefined }) : undefined,
    log: (evento, datos) => console.log("AVISO", evento, datos ?? ""),
  },
});
const consumidor = crearConsumidorEventos({ servicio: "recommendation", manejadores: manejadoresDeEventos(almacen) });
/** Aplica un evento con el consumidor real; si falla lanza, y quien lo publicó lo avisa. */
const recibir = async (cuerpo: string) => {
  const r = await consumidor({ Records: [{ messageId: "local", body: cuerpo }] } as SQSEvent);
  if (r.batchItemFailures.length) throw new Error("falló el evento");
  return {};
};

createServer(async (req, res) => {
  const headers = new Headers();
  for (const [k, v] of Object.entries(req.headers)) if (v) headers.set(k, Array.isArray(v) ? v.join(", ") : v);
  const trozos: Buffer[] = [];
  for await (const t of req) trozos.push(t as Buffer);
  const cuerpo = Buffer.concat(trozos);
  const ruta = req.url ?? "/";
  const responder = (estado: number, datos: unknown) => void res.writeHead(estado, { "content-type": "application/json" }).end(JSON.stringify(datos));
  try {
    // Lo que en AWS es la función `Events`.
    if (CONECTADO && ruta === "/_local/eventos") return responder(200, await recibir(cuerpo.toString()));
    const conCuerpo = req.method !== "GET" && req.method !== "HEAD" && cuerpo.length > 0;
    const peticion = new Request(`http://localhost:${PUERTO}${ruta}`, { method: req.method, headers, body: conCuerpo ? cuerpo : undefined });
    const r = await app.fetch(peticion, entornoConIdentidad(await identidadDe(headers)));
    res.writeHead(r.status, Object.fromEntries(r.headers)).end(Buffer.from(await r.arrayBuffer()));
    console.log(`${req.method} ${ruta} -> ${r.status}`);
  } catch (error) {
    console.error(`${req.method} ${ruta} -> 502`, error);
    responder(502, { codigo: "DEPENDENCIA_NO_DISPONIBLE", mensaje: "Un servicio local no responde. Revisa que los cuatro estén encendidos." });
  }
}).listen(PUERTO, "127.0.0.1", () => console.log(`Listo en http://localhost:${PUERTO}${CONECTADO ? " (conectado)" : ""}`));
