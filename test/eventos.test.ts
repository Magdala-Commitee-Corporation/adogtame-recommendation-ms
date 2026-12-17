import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { crearConsumidorEventos } from "@adogtame/shared/events";
import type { SQSEvent } from "aws-lambda";
import { manejadoresDeEventos } from "../src/eventos.js";
import { crearAlmacenMemoria, ID_PERSONA, ID_USUARIO, miembro, testValido } from "./helpers.js";

const evento = (tipo: string, datos: unknown, fecha = "2026-12-15T12:00:00.000Z"): SQSEvent => ({
  Records: [
    {
      messageId: "m1",
      body: JSON.stringify({ idEvento: "00000000-0000-4000-8000-0000000000e1", tipo, fecha, datos }),
    } as SQSEvent["Records"][number],
  ],
});

const guardar = (almacen: ReturnType<typeof crearAlmacenMemoria>["almacen"], idPersona: string, idUsuario: string, actualizadoEn: string) =>
  almacen.guardar(idPersona, { ...testValido(), idUsuario, actualizadoEn });

describe("CuentaEliminada (RN-53, RF-11, RF-28)", () => {
  const preparar = () => {
    const { almacen, items } = crearAlmacenMemoria();
    return { almacen, items, handler: crearConsumidorEventos({ servicio: "recommendation", manejadores: manejadoresDeEventos(almacen) }) };
  };
  const datos = (idUsuario: string, fechaCambio = "2026-12-15T12:00:00.000Z") => ({ idUsuario, fechaCambio });

  test("borra el test de esa cuenta buscándolo por idUsuario, sin tocar el de otras", async () => {
    const { almacen, items, handler } = preparar();
    await guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-01T00:00:00.000Z");
    await guardar(almacen, miembro(2).idPersona!, miembro(2).idUsuario, "2026-12-01T00:00:00.000Z");
    const r = await handler(evento("CuentaEliminada", datos(ID_USUARIO)));
    assert.deepEqual(r.batchItemFailures, []);
    assert.deepEqual([...items.keys()], [miembro(2).idPersona]);
  });

  test("es idempotente: repetir el evento o una cuenta sin test no falla", async () => {
    const { almacen, handler } = preparar();
    await guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-01T00:00:00.000Z");
    for (let i = 0; i < 2; i++) assert.deepEqual((await handler(evento("CuentaEliminada", datos(ID_USUARIO)))).batchItemFailures, []);
    assert.deepEqual((await handler(evento("CuentaEliminada", datos(miembro(9).idUsuario)))).batchItemFailures, []);
  });

  test("un test guardado después del cambio (cuenta restaurada) no se borra con un evento tardío", async () => {
    const { almacen, items, handler } = preparar();
    await guardar(almacen, ID_PERSONA, ID_USUARIO, "2026-12-20T00:00:00.000Z");
    await handler(evento("CuentaEliminada", datos(ID_USUARIO, "2026-12-10T00:00:00.000Z"), "2026-12-10T00:00:00.000Z"));
    assert.equal(items.size, 1);
  });

  test("ignora CuentaRestaurada: el test no se recupera", async () => {
    const { handler } = preparar();
    const r = await handler(evento("CuentaRestaurada", datos(ID_USUARIO)));
    assert.deepEqual(r.batchItemFailures, []);
  });

  test("un fallo del almacén devuelve el mensaje a la cola para reintentar", async () => {
    const { almacen } = preparar();
    const roto = { ...almacen, eliminarPorUsuario: async () => Promise.reject(new Error("DynamoDB")) };
    const handler = crearConsumidorEventos({ servicio: "recommendation", manejadores: manejadoresDeEventos(roto) });
    const r = await handler(evento("CuentaEliminada", datos(ID_USUARIO)));
    assert.deepEqual(r.batchItemFailures, [{ itemIdentifier: "m1" }]);
  });
});
