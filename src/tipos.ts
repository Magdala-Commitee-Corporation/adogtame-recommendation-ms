import type { PerroCandidato } from "@adogtame/shared";

/** Perro tal como lo muestra la web (`PerroResumen` de `adogtame-web/src/api/tipos.ts`). */
export interface PerroResumenWeb {
  idPerro: string;
  nombre: string;
  fechaNacimiento: string;
  tamano: PerroCandidato["tamano"];
  sexo: PerroCandidato["sexo"];
  estado: "disponible";
  fotoPrincipal: string | null;
}

export interface Recomendacion {
  perro: PerroResumenWeb;
  porQueEncaja: string;
  loQueDebesSaber: string;
}

export interface RespuestaRecomendaciones {
  recomendaciones: Recomendacion[];
  /** `ia` si eligió el Servicio de IA; `respaldo` si se usó la fórmula con plantillas. */
  fuente: "ia" | "respaldo";
  /** Solo cuando no hay candidatos (MSG-REC-03). */
  mensaje?: string;
}
