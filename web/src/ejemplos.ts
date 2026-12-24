// Datos de ejemplo de los tests, con nombres genericos.
import type { Mapa, Nodo } from "./modelo";
import type { Evento, GastoModelo, Resumen } from "./vivo";

export const AHORA = Date.parse("2026-06-01T12:00:00.000Z");

let siguiente = 0;
export function evento(extra: Partial<Evento> = {}): Evento {
  siguiente += 1;
  return { id: siguiente, ts: new Date(AHORA).toISOString(), origen: "agente", tipo: "llamada", ...extra };
}

export function resumen(extra: Partial<Resumen> = {}): Resumen {
  return {
    ok: true,
    generado_en: new Date(AHORA).toISOString(),
    error: null,
    error_emisores: null,
    horas: 24,
    eventos: 0,
    coste_estimado: null,
    sin_coste: 0,
    por_modelo: [],
    por_regla: [],
    piezas: [],
    emisores: [],
    recientes: [],
    ultimo_id: 0,
    ...extra,
  };
}

export function gastoModelo(extra: Partial<GastoModelo> = {}): GastoModelo {
  return { modelo: "claude-ejemplo", motor: "script", eventos: 1, tokens_entrada: null, tokens_salida: null, coste_estimado: null, sin_coste: 1, ...extra };
}

export function nodo(id: string, nombre = id): Nodo {
  return {
    id,
    nombre,
    capa: "codigo",
    tipo: "servicio",
    fase: "F0",
    dueno: "persona-a",
    riesgo: "bajo",
    ejecuta: "script",
    identidad: "ninguna",
    donde: "servidor",
    existe: true,
    estado: "hecho",
  };
}

export const MAPA = {
  version: 1,
  actualizado: "2026-01-01",
  generado_en: "2026-06-01T12:00:00Z",
  token_caduca: null,
  error: null,
  errores_manifiesto: [],
  en_vivo: true,
  fases: ["F0", "F1"],
  capas: [{ id: "codigo", orden: 3, nombre: "Código" }],
  nodos: [nodo("agente", "Agente de ejemplo"), nodo("memoria", "Memoria")],
  aristas: [{ de: "agente", a: "memoria", tipo: "lee", protocolo: "HTTP" }],
} as Mapa;
