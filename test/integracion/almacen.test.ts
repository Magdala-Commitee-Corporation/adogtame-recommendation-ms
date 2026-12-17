/**
 * Integración del almacén real (`src/almacen.ts`) con DynamoDB Local (`compose.yaml`).
 * La tabla repite la de `sst.config.ts`: si cambia allí, hay que cambiarla aquí.
 */
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { setTimeout as esperar } from "node:timers/promises";
import { CreateTableCommand, DeleteTableCommand, DynamoDBClient, ListTablesCommand, waitUntilTableExists } from "@aws-sdk/client-dynamodb";
import { DynamoDBDocumentClient, PutCommand, QueryCommand } from "@aws-sdk/lib-dynamodb";
import { claveTest, crearAlmacenDynamo, type TestGuardado } from "../../src/almacen.js";
import { testValido } from "../helpers.js";

// Se detiene antes de cualquier llamada si la base no es local.
const endpoint = process.env.AWS_ENDPOINT_URL_DYNAMODB;
if (!endpoint || !["localhost", "127.0.0.1"].includes(new URL(endpoint).hostname)) {
  throw new Error(`Las pruebas de integración solo corren contra DynamoDB local; endpoint: ${endpoint ?? "sin definir"}`);
}

const tabla = `recommendation-it-${Date.now()}`;
const admin = new DynamoDBClient({ endpoint });
// Sin cliente explícito: se prueba la misma configuración que usa la Lambda.
const almacen = crearAlmacenDynamo(tabla);

const guardado = (idUsuario: string, actualizadoEn: string, extra: Partial<TestGuardado> = {}): TestGuardado => ({
  ...testValido(),
  idUsuario,
  actualizadoEn,
  ...extra,
});

/** El contenedor puede tardar unos segundos en aceptar peticiones. */
const esperarBase = async () => {
  for (let intento = 1; ; intento++) {
    try {
      await admin.send(new ListTablesCommand({}));
      return;
    } catch (error) {
      if (intento === 30) throw error;
      await esperar(1000);
    }
  }
};

before(async () => {
  await esperarBase();
  await admin.send(
    new CreateTableCommand({
      TableName: tabla,
      BillingMode: "PAY_PER_REQUEST",
      AttributeDefinitions: [
        { AttributeName: "pk", AttributeType: "S" },
        { AttributeName: "sk", AttributeType: "S" },
        { AttributeName: "idUsuario", AttributeType: "S" },
      ],
      KeySchema: [
        { AttributeName: "pk", KeyType: "HASH" },
        { AttributeName: "sk", KeyType: "RANGE" },
      ],
      GlobalSecondaryIndexes: [
        { IndexName: "PorUsuario", KeySchema: [{ AttributeName: "idUsuario", KeyType: "HASH" }], Projection: { ProjectionType: "ALL" } },
      ],
    }),
  );
  await waitUntilTableExists({ client: admin, maxWaitTime: 30 }, { TableName: tabla });
});

after(async () => {
  await admin.send(new DeleteTableCommand({ TableName: tabla }));
  admin.destroy();
});

describe("almacén en DynamoDB: test del usuario", () => {
  test("sin test devuelve undefined", async () => {
    assert.equal(await almacen.obtener("nadie"), undefined);
  });

  test("guarda y lee con las claves de la tabla", async () => {
    const t = guardado("u-1", "2026-12-01T00:00:00.000Z", { comentario: "tranquilo" });
    await almacen.guardar("p-1", t);
    assert.deepEqual(await almacen.obtener("p-1"), { ...claveTest("p-1"), ...t });
  });

  test("guardar reemplaza el test y admite un comentario undefined", async () => {
    await almacen.guardar("p-2", guardado("u-2", "2026-12-01T00:00:00.000Z", { comentario: "antes" }));
    await almacen.guardar("p-2", guardado("u-2", "2026-12-02T00:00:00.000Z", { comentario: undefined }));
    const leido = await almacen.obtener("p-2");
    assert.equal(leido?.actualizadoEn, "2026-12-02T00:00:00.000Z");
    assert.equal("comentario" in leido!, false);
  });

  test("eliminar borra y es idempotente", async () => {
    await almacen.guardar("p-3", guardado("u-3", "2026-12-01T00:00:00.000Z"));
    await almacen.eliminar("p-3");
    await almacen.eliminar("p-3");
    assert.equal(await almacen.obtener("p-3"), undefined);
  });
});

describe("almacén en DynamoDB: CuentaEliminada", () => {
  const cambio = "2026-12-10T00:00:00.000Z";

  test("borra por el índice PorUsuario solo el test de esa cuenta", async () => {
    await almacen.guardar("p-4", guardado("u-4", "2026-12-01T00:00:00.000Z"));
    await almacen.guardar("p-5", guardado("u-5", "2026-12-01T00:00:00.000Z"));
    assert.equal(await almacen.eliminarPorUsuario("u-4", cambio), 1);
    assert.equal(await almacen.obtener("p-4"), undefined);
    assert.ok(await almacen.obtener("p-5"));
    assert.equal(await almacen.eliminarPorUsuario("u-4", cambio), 0);
  });

  test("conserva un test guardado después del cambio", async () => {
    await almacen.guardar("p-6", guardado("u-6", "2026-12-20T00:00:00.000Z"));
    assert.equal(await almacen.eliminarPorUsuario("u-6", cambio), 0);
    assert.ok(await almacen.obtener("p-6"));
  });

  test("conserva un test reemplazado entre la consulta y el borrado", async () => {
    await almacen.guardar("p-7", guardado("u-7", "2026-12-01T00:00:00.000Z"));
    const real = DynamoDBDocumentClient.from(new DynamoDBClient({ endpoint }));
    const conCarrera = {
      send: async (comando: any) => {
        const respuesta = await real.send(comando);
        if (comando instanceof QueryCommand) {
          const nuevo = { ...claveTest("p-7"), ...guardado("u-7", "2026-12-20T00:00:00.000Z") };
          await real.send(new PutCommand({ TableName: tabla, Item: nuevo }));
        }
        return respuesta;
      },
    } as any;
    assert.equal(await crearAlmacenDynamo(tabla, conCarrera).eliminarPorUsuario("u-7", cambio), 0);
    assert.equal((await almacen.obtener("p-7"))?.actualizadoEn, "2026-12-20T00:00:00.000Z");
    real.destroy();
  });
});

describe("almacén en DynamoDB: tope de llamadas a la IA", () => {
  test("cuenta hasta el tope y cada mes va por separado", async () => {
    assert.equal(await almacen.reservarLlamadaIA("2026-11", 2), true);
    assert.equal(await almacen.reservarLlamadaIA("2026-11", 2), true);
    assert.equal(await almacen.reservarLlamadaIA("2026-11", 2), false);
    assert.equal(await almacen.reservarLlamadaIA("2026-12", 2), true);
  });
});
