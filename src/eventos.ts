import type { Manejadores } from "@adogtame/shared/events";
import type { AlmacenTest } from "./almacen.js";

/**
 * `CuentaEliminada` borra el test de esa cuenta de forma definitiva (RN-53). Solo trae `idUsuario`, así
 * que el test lleva `idUsuario` y se busca por el índice `PorUsuario`. Es idempotente por naturaleza
 * (borrar lo ya borrado no hace nada) y no borra un test guardado después del cambio, por si el evento
 * llega tarde tras restaurar la cuenta. `CuentaRestaurada` no se consume: el test no se recupera.
 */
export const manejadoresDeEventos = (almacen: AlmacenTest): Manejadores => ({
  CuentaEliminada: async (evento) => {
    await almacen.eliminarPorUsuario(evento.datos.idUsuario, evento.datos.fechaCambio);
  },
});
