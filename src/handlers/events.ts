import { crearConsumidorSqs } from "@adogtame/shared/events";
import { crearAlmacenDynamo } from "../almacen.js";
import { manejadoresDeEventos } from "../eventos.js";

/** Consume `CuentaEliminada` del tema de Auth (adog_MS.md §6.5). */
export const handler = crearConsumidorSqs({
  servicio: "recommendation",
  manejadores: manejadoresDeEventos(crearAlmacenDynamo(process.env.RECOMMENDATION_TABLE!)),
});
