import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { afinidad, estaExcluido, preseleccionar, rasgosDe, textoPorQue, textoSaber } from "../src/dominio.js";
import { AHORA, perro, testValido } from "./helpers.js";

const cerca = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);
const puntaje = (t: ReturnType<typeof testValido>, p = perro()) => afinidad(t, rasgosDe(p, AHORA));

// Datos fijos con valores calculados a mano (adog_REC.md §5 y §6.2).
const cachorroPequeno = perro({ nombre: "A", fechaNacimiento: "2026-10-15", tamano: "pequeno" }); // edad +1, tamaño -1
const jovenMedianoEsperando = perro({ nombre: "B", fechaNacimiento: "2024-12-15", fechaPublicacion: "2026-06-18T12:00:00Z" }); // +0,5 / 0 / 180 días
const adultoGrande = perro({ nombre: "C", tamano: "grande" }); // -0,5 / +1
const seniorPequeno = perro({ nombre: "D", fechaNacimiento: "2015-01-01", tamano: "pequeno" }); // -1 / -1

describe("rasgos del perro", () => {
  test("grupos de edad en los límites (cachorro < 1, joven < 3, adulto hasta 8, senior > 8)", () => {
    const g = (fechaNacimiento: string) => rasgosDe(perro({ fechaNacimiento }), AHORA).grupoEdad;
    assert.equal(g("2025-12-16"), "cachorro"); // 11 meses
    assert.equal(g("2025-12-15"), "joven"); // 12 meses
    assert.equal(g("2023-12-16"), "joven");
    assert.equal(g("2023-12-15"), "adulto"); // 36 meses
    assert.equal(g("2018-12-15"), "adulto"); // justo 8 años
    assert.equal(g("2018-12-14"), "senior"); // 8 años y un día
  });

  test("espera: días publicado / 180 con tope en 1", () => {
    const e = (fechaPublicacion: string) => rasgosDe(perro({ fechaPublicacion }), AHORA).espera;
    cerca(e("2026-12-15T12:00:00Z"), 0);
    cerca(e("2026-09-16T12:00:00Z"), 0.5); // 90 días
    cerca(e("2025-01-01T00:00:00Z"), 1);
  });

  test("cuidados: -1 si está esterilizado y con vacunas; +1 si falta alguno. Necesidades: texto no vacío", () => {
    assert.equal(rasgosDe(perro(), AHORA).cuidadosN, -1);
    assert.equal(rasgosDe(perro({ esterilizado: false }), AHORA).cuidadosN, 1);
    assert.equal(rasgosDe(perro({ vacunasAlDia: false }), AHORA).cuidadosN, 1);
    assert.equal(rasgosDe(perro({ necesidadesEspeciales: "  " }), AHORA).necesidadesN, 0);
    assert.equal(rasgosDe(perro({ necesidadesEspeciales: "Ciego" }), AHORA).necesidadesN, 1);
  });
});

describe("fórmula de afinidad", () => {
  test("ritmo activo favorece cachorros y jóvenes; tranquilo, adultos y seniors", () => {
    const activo = testValido({ ritmo: 1 });
    cerca(puntaje(activo, cachorroPequeno), 0.5);
    cerca(puntaje(activo, jovenMedianoEsperando), 0.5 + 0.3);
    cerca(puntaje(activo, adultoGrande), 0);
    cerca(puntaje(activo, seniorPequeno), -1.5);
    cerca(puntaje(testValido({ ritmo: -1 }), seniorPequeno), 1.5);
  });

  test("dedicación y experiencia pesan 0,7 y 0,5", () => {
    const exigente = perro({ necesidadesEspeciales: "Ciego", esterilizado: false, pelaje: "largo", tamano: "grande" });
    // dedicación: 0,7 * 1 * (1 + 1 + 1) / 3 ; experiencia: 0,5 * 1 * (1 + 1) / 2
    cerca(puntaje(testValido({ dedicacion: 1 }), exigente), 0.7);
    cerca(puntaje(testValido({ experiencia: 1 }), exigente), 0.5);
    cerca(puntaje(testValido({ dedicacion: -1, experiencia: -1 }), exigente), -1.2);
  });

  test("vivienda penaliza a los grandes sin excluirlos (RN-44)", () => {
    cerca(puntaje(testValido({ vivienda: "departamento" }), adultoGrande), -1.5);
    cerca(puntaje(testValido({ vivienda: "casa_sin_patio" }), adultoGrande), -0.5);
    cerca(puntaje(testValido({ vivienda: "casa_con_patio" }), adultoGrande), 0);
    cerca(puntaje(testValido({ vivienda: "departamento" }), perro()), 0);
    const t = testValido({ vivienda: "departamento" });
    assert.equal(estaExcluido(t, rasgosDe(adultoGrande, AHORA)), false);
  });

  test("la espera siempre suma", () => {
    cerca(puntaje(testValido(), jovenMedianoEsperando), 0.3);
  });

  test("el comentario no influye en la afinidad (RN-39)", () => {
    const a = testValido({ ritmo: 1, comentario: "Busco un perro dormilón" });
    const b = testValido({ ritmo: 1 });
    for (const p of [cachorroPequeno, adultoGrande, seniorPequeno]) cerca(puntaje(a, p), puntaje(b, p));
  });
});

describe("exclusiones y preselección", () => {
  test("más de 8 horas solo excluye cachorros; no aceptar necesidades excluye esos perros (RN-43)", () => {
    const especial = perro({ necesidadesEspeciales: "Sordo" });
    const ids = (t: ReturnType<typeof testValido>) => preseleccionar(t, [cachorroPequeno, adultoGrande, especial], AHORA).map((r) => r.perro.nombre);
    assert.deepEqual(ids(testValido({ horasSolo: "mas_8" })).sort(), [adultoGrande.nombre, especial.nombre].sort());
    assert.deepEqual(ids(testValido({ aceptaNecesidades: false })).sort(), [cachorroPequeno.nombre, adultoGrande.nombre].sort());
    assert.equal(ids(testValido({ horasSolo: "entre_4_8", aceptaNecesidades: true })).length, 3);
  });

  test("ordena por afinidad de mayor a menor con datos fijos", () => {
    const orden = preseleccionar(testValido({ ritmo: 1 }), [seniorPequeno, adultoGrande, cachorroPequeno, jovenMedianoEsperando], AHORA);
    assert.deepEqual(orden.map((r) => r.perro.nombre), ["B", "A", "C", "D"]);
  });

  test("a igual afinidad va primero el publicado hace más tiempo (RN-45)", () => {
    const reciente = perro({ nombre: "reciente", fechaPublicacion: "2026-12-15T11:00:00Z" });
    const viejo = perro({ nombre: "viejo", fechaPublicacion: "2026-12-15T10:00:00Z" });
    // Menos de un día publicados: misma espera (0) y misma afinidad.
    const orden = preseleccionar(testValido(), [reciente, viejo], AHORA).map((r) => r.perro.nombre);
    assert.deepEqual(orden, ["viejo", "reciente"]);
  });

  test("toma como máximo 20 (RN-51)", () => {
    const muchos = Array.from({ length: 35 }, () => perro());
    assert.equal(preseleccionar(testValido(), muchos, AHORA).length, 20);
  });
});

describe("plantillas de respaldo", () => {
  const r = (extra: Parameters<typeof perro>[0]) => rasgosDe(perro(extra), AHORA);

  test("«Por qué encaja»: la primera condición que aplique", () => {
    assert.equal(textoPorQue(testValido({ ritmo: 1 }), r({ fechaNacimiento: "2025-06-01" })), "Tiene energía para acompañar tu ritmo activo.");
    assert.equal(textoPorQue(testValido({ ritmo: -1 }), r({})), "Es de carácter tranquilo, ideal para tu vida en casa.");
    assert.equal(textoPorQue(testValido({ ritmo: 0 }), r({ fechaPublicacion: "2025-01-01T00:00:00Z" })), "Lleva mucho tiempo esperando un hogar.");
    assert.equal(textoPorQue(testValido({ ritmo: 0 }), r({})), "Se ajusta a tu espacio y al tiempo que puedes dedicarle.");
  });

  test("«Lo que debes saber»: orden de prioridad y siempre hay texto", () => {
    assert.match(textoSaber(r({ necesidadesEspeciales: "Ciego", tamano: "grande" })), /necesidades especiales/);
    assert.match(textoSaber(r({ fechaNacimiento: "2026-10-01" })), /cachorro/);
    assert.match(textoSaber(r({ tamano: "grande" })), /grande/);
    assert.match(textoSaber(r({ fechaNacimiento: "2010-01-01" })), /senior/);
    assert.match(textoSaber(r({ esterilizado: false })), /cuidados pendientes/);
    assert.match(textoSaber(r({ pelaje: "largo" })), /pelaje largo/);
    assert.match(textoSaber(r({})), /adaptarse a un hogar nuevo/);
  });
});
