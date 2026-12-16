/**
 * Pruebas de contrato Recommendation <-> Dogs (ADO-27), contra los esquemas de `@adogtame/shared/contracts`:
 * los candidatos que usan las pruebas cumplen `PerroCandidatoSchema` (con y sin `descripcion`), los argumentos
 * que envía este servicio cumplen el contrato de `candidatos` y un fallo de Dogs no rompe la respuesta de forma
 * inesperada (DEPENDENCIA_NO_DISPONIBLE).
 */
import assert from "node:assert/strict";
import { test } from "node:test";
import { dependenciaNoDisponible } from "@adogtame/shared";
import { PerroCandidatoSchema, contratos } from "@adogtame/shared/contracts";
import { crearAppDePrueba, perro, testValido } from "./helpers.js";

test("los candidatos de prueba cumplen el contrato de Dogs, con y sin descripción", () => {
  for (const extra of [{}, { descripcion: "Muy cariñoso" }, { descripcion: null }]) {
    const r = PerroCandidatoSchema.safeParse(perro(extra));
    assert.ok(r.success, JSON.stringify(r.error));
  }
  assert.equal(PerroCandidatoSchema.safeParse({ ...perro(), tamano: "enorme" }).success, false);
});

test("los argumentos que se envían a Dogs cumplen el contrato de candidatos y el resultado se entiende", async () => {
  const t = crearAppDePrueba({ perros: Array.from({ length: 8 }, () => perro({ descripcion: "Juguetón" })) });
  assert.equal((await t.llamar("PUT", "/test", { ...testValido(), horasSolo: "mas_8", aceptaNecesidades: false })).status, 204);
  const res = await t.llamar("GET", "/recommendations");
  assert.equal(res.status, 200);
  assert.equal(t.llamadasDogs.length, 1);
  const parsed = contratos.dogs.candidatos.args.safeParse(t.llamadasDogs[0]);
  assert.ok(parsed.success, JSON.stringify(parsed.error));
  assert.equal(parsed.data.excluirCachorros, true, "más de 8 horas solo: sin cachorros");
  assert.equal(parsed.data.excluirNecesidadesEspeciales, true);
  const cuerpo = (await res.json()) as any;
  assert.equal(cuerpo.recomendaciones.length, 6);
});

test("si Dogs no responde, la petición termina con DEPENDENCIA_NO_DISPONIBLE y no con un error interno", async () => {
  const t = crearAppDePrueba({ candidatos: async () => { throw dependenciaNoDisponible(502); } });
  await t.llamar("PUT", "/test", testValido());
  const res = await t.llamar("GET", "/recommendations");
  assert.equal(res.status, 502);
  assert.equal(((await res.json()) as any).codigo, "DEPENDENCIA_NO_DISPONIBLE");
});
