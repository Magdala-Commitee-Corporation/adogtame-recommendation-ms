import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { admin, crearAppDePrueba, ID_PERSONA, miembro, refugio, testValido, yo } from "./helpers.js";

const json = async (r: Response) => (await r.json()) as Record<string, any>;

describe("PUT /test: validación (RF-13)", () => {
  test("guarda las 7 respuestas y GET las devuelve tal cual (RN-39)", async () => {
    const { llamar } = crearAppDePrueba();
    const cuerpo = testValido({ ritmo: 1, vivienda: "departamento", comentario: "Busco un perro tranquilo" });
    assert.equal((await llamar("PUT", "/test", cuerpo)).status, 204);
    const res = await llamar("GET", "/test");
    assert.equal(res.status, 200);
    assert.deepEqual(await json(res), cuerpo);
  });

  test("el comentario es opcional", async () => {
    const { llamar } = crearAppDePrueba();
    assert.equal((await llamar("PUT", "/test", testValido())).status, 204);
    assert.equal("comentario" in (await json(await llamar("GET", "/test"))), false);
  });

  test("un test incompleto se rechaza con MSG-REC-06 y detalle por campo", async () => {
    const { llamar, items } = crearAppDePrueba();
    const { horasSolo: _h, ...incompleto } = testValido();
    const res = await llamar("PUT", "/test", incompleto);
    assert.equal(res.status, 400);
    const cuerpo = await json(res);
    assert.equal(cuerpo.codigo, "VALIDACION");
    assert.equal(cuerpo.mensaje, "Responde todas las preguntas obligatorias.");
    assert.ok(cuerpo.detalles.some((d: any) => d.campo === "horasSolo"));
    assert.equal(items.size, 0);
  });

  test("rechaza valores fuera de las opciones y un cuerpo que no es JSON", async () => {
    const { llamar, app } = crearAppDePrueba();
    for (const malo of [{ ritmo: 2 }, { vivienda: "castillo" }, { horasSolo: "siempre" }, { aceptaNecesidades: "si" }, { experiencia: "1" }]) {
      assert.equal((await llamar("PUT", "/test", { ...testValido(), ...malo })).status, 400, JSON.stringify(malo));
    }
    const res = await app.request("/test", { method: "PUT", body: "no es json" }, (await import("@adogtame/shared/testing")).entornoConIdentidad(yo));
    assert.equal(res.status, 400);
  });

  test("el comentario admite 150 caracteres y no más (MSG-REC-07)", async () => {
    const { llamar } = crearAppDePrueba();
    assert.equal((await llamar("PUT", "/test", testValido({ comentario: "a".repeat(150) }))).status, 204);
    const res = await llamar("PUT", "/test", testValido({ comentario: "a".repeat(151) }));
    assert.equal(res.status, 400);
    assert.equal((await json(res)).mensaje, "El comentario admite hasta 150 caracteres.");
  });

  test("el comentario se sanitiza (etiquetas y caracteres de control)", async () => {
    const { llamar } = crearAppDePrueba();
    await llamar("PUT", "/test", testValido({ comentario: "  Hola <script>alert(1)</script> mundo\u0000  " }));
    assert.equal((await json(await llamar("GET", "/test"))).comentario, "Hola alert(1) mundo");
  });

  test("guardar de nuevo reemplaza el test (RN-40)", async () => {
    const { llamar, items } = crearAppDePrueba();
    await llamar("PUT", "/test", testValido({ ritmo: -1, comentario: "antes" }));
    await llamar("PUT", "/test", testValido({ ritmo: 1 }));
    assert.equal(items.size, 1);
    const t = await json(await llamar("GET", "/test"));
    assert.equal(t.ritmo, 1);
    assert.equal("comentario" in t, false);
  });
});

describe("acceso (RN-41, RN-42)", () => {
  test("el refugio no hace el test: 403 SIN_PERMISO en todas las rutas", async () => {
    const { llamar } = crearAppDePrueba();
    for (const [m, r, c] of [["PUT", "/test", testValido()], ["GET", "/test"], ["DELETE", "/test"], ["GET", "/recommendations"]] as const) {
      const res = await llamar(m, r, c, refugio);
      assert.equal(res.status, 403, `${m} ${r}`);
      assert.equal((await json(res)).codigo, "SIN_PERMISO");
    }
  });

  test("el visitante recibe 401", async () => {
    const { llamar } = crearAppDePrueba();
    assert.equal((await llamar("GET", "/test", undefined, null)).status, 401);
    assert.equal((await llamar("GET", "/recommendations", undefined, null)).status, 401);
  });

  test("solo el dueño ve su test: otro usuario, incluido el administrador, no lo ve", async () => {
    const { llamar } = crearAppDePrueba();
    await llamar("PUT", "/test", testValido({ comentario: "privado" }));
    for (const otro of [miembro(7), admin]) {
      const res = await llamar("GET", "/test", undefined, otro);
      assert.equal(res.status, 404);
      assert.equal(JSON.stringify(await json(res)).includes("privado"), false);
    }
    assert.equal((await llamar("GET", "/test")).status, 200);
  });

  test("la ruta no acepta identificadores ajenos: ni en la ruta ni en el cuerpo", async () => {
    const { llamar, items } = crearAppDePrueba();
    await llamar("PUT", "/test", testValido({ comentario: "privado" }));
    assert.equal((await llamar("GET", `/test/${ID_PERSONA}`, undefined, admin)).status, 404);
    // Un idPersona en el cuerpo no cambia a quién pertenece el test.
    await llamar("PUT", "/test", { ...testValido(), idPersona: "otro", idUsuario: "otro" }, miembro(3));
    assert.deepEqual([...items.keys()].sort(), [ID_PERSONA, miembro(3).idPersona].sort());
  });

  test("el administrador es adoptante: hace su propio test", async () => {
    const { llamar } = crearAppDePrueba();
    assert.equal((await llamar("PUT", "/test", testValido(), admin)).status, 204);
    assert.equal((await llamar("GET", "/test", undefined, admin)).status, 200);
  });

  test("un adoptante sin idPersona recibe 403", async () => {
    const { llamar } = crearAppDePrueba();
    assert.equal((await llamar("GET", "/test", undefined, { ...yo, idPersona: null })).status, 403);
  });
});

describe("DELETE /test (RF-15, RN-53)", () => {
  test("borra el test de forma definitiva y es idempotente", async () => {
    const { llamar, items } = crearAppDePrueba();
    await llamar("PUT", "/test", testValido());
    assert.equal((await llamar("DELETE", "/test")).status, 204);
    assert.equal(items.size, 0);
    assert.equal((await llamar("GET", "/test")).status, 404);
    assert.equal((await llamar("DELETE", "/test")).status, 204);
  });

  test("solo borra el test propio", async () => {
    const { llamar, items } = crearAppDePrueba();
    await llamar("PUT", "/test", testValido());
    await llamar("PUT", "/test", testValido(), miembro(2));
    await llamar("DELETE", "/test", undefined, miembro(2));
    assert.deepEqual([...items.keys()], [ID_PERSONA]);
  });
});
