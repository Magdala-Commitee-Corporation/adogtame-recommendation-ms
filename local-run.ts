/**
 * Recommendation en local, sin AWS: almacén real (`src/almacen.ts`) sobre DynamoDB Local (compose.yaml).
 *   docker compose up -d && npx tsx scripts/local.ts
 * Sustituido: Dogs (perros de ejemplo). Sin GEMINI_API_KEY responde con las plantillas de respaldo;
 * con ella llama a la IA real.
 * La sesión se simula con `x-demo-usuario: ana | luis | refugio`; sin la cabecera, visitante.
 */
import { createServer } from "node:http";
import { setTimeout as esperar } from "node:timers/promises";
import { CreateTableCommand, DynamoDBClient, ListTablesCommand, ResourceInUseException, waitUntilTableExists } from "@aws-sdk/client-dynamodb";
import { DynamoDBDocumentClient } from "@aws-sdk/lib-dynamodb";
import type { Identidad } from "@adogtame/shared";
import { entornoConIdentidad } from "@adogtame/shared/testing";
import { crearAlmacenDynamo } from "./src/almacen.js";
import { createApp } from "./src/app.js";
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

const apiKey = process.env.GEMINI_API_KEY?.trim();
const app = createApp({
  almacen: crearAlmacenDynamo(TABLA, doc),
  stage: "local",
  recomendar: {
    // Las exclusiones del test también las aplica el servicio (`preseleccionar`).
    candidatos: async () => perros,
    ia: apiKey ? crearGemini({ apiKey, modelo: process.env.GEMINI_MODEL || undefined }) : undefined,
    log: (evento, datos) => console.log("AVISO", evento, datos ?? ""),
  },
});

/** Adapta node:http a la app de Hono, entregando la identidad como lo haría el autorizador de API Gateway. */
createServer(async (req, res) => {
  const headers = new Headers();
  for (const [k, v] of Object.entries(req.headers)) if (v) headers.set(k, Array.isArray(v) ? v.join(", ") : v);
  const trozos: Buffer[] = [];
  for await (const t of req) trozos.push(t as Buffer);
  const conCuerpo = req.method !== "GET" && req.method !== "HEAD" && trozos.length > 0;
  const peticion = new Request(`http://localhost:${PUERTO}${req.url}`, { method: req.method, headers, body: conCuerpo ? Buffer.concat(trozos) : undefined });
  const identidad = usuarios[headers.get("x-demo-usuario") ?? ""] ?? null;
  const r = await app.fetch(peticion, entornoConIdentidad(identidad));
  res.writeHead(r.status, Object.fromEntries(r.headers));
  res.end(Buffer.from(await r.arrayBuffer()));
  console.log(`${req.method} ${req.url} -> ${r.status}`);
}).listen(PUERTO, "127.0.0.1", () => console.log(`Listo en http://localhost:${PUERTO}`));