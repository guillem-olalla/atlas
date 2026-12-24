// Lo que pasa en directo: que se enciende, que falta declarar y como se cuenta en palabras. Todo puro.
// Regla de la casa: lo que no se sabe es «sin datos», nunca un cero.

import type { Arista, Mapa, Nodo } from "./modelo";

/** Un evento del recolector: los campos de la lista blanca y su id. */
export interface Evento {
  id: number;
  ts: string;
  origen: string;
  tipo: string;
  destino?: string;
  agente?: string;
  issue?: number;
  pr?: number;
  resultado?: string;
  latencia_ms?: number;
  coste_estimado?: number;
  despliegue?: string;
  motor?: string;
  modelo?: string;
  tokens_entrada?: number;
  tokens_salida?: number;
  regla_router?: string;
}

export interface GastoModelo {
  modelo: string;
  motor: string | null;
  eventos: number;
  tokens_entrada: number | null;
  tokens_salida: number | null;
  coste_estimado: number | null;
  sin_coste: number;
}

export interface CuentaEmisor {
  emisor: string;
  rechazados: number | null;
  frenados: number | null;
  sin_guardar: number | null;
}

/** GET /estado. */
export interface Resumen {
  ok: boolean;
  error: string | null;
  error_emisores: string | null;
  horas: number;
  eventos: number;
  coste_estimado: number | null;
  sin_coste: number;
  por_modelo: GastoModelo[];
  por_regla: { regla_router: string; modelo: string | null; eventos: number; ultimo: string }[];
  piezas: { id: string; eventos: number; ultimo: string; declarada: boolean | null }[];
  emisores: CuentaEmisor[];
  recientes: Evento[];
  ultimo_id: number;
}

/** Un evento y el momento (ms) desde el que cuenta su luz. */
export interface Visto {
  evento: Evento;
  luz: number;
}

/** Como fue la ultima lectura del resumen. Solo con «bien» se puede decir que no ha pasado nada. */
export type Lectura = "pendiente" | "bien" | "fallida";

export const NO_LEIDO: Record<Exclude<Lectura, "bien">, string> = {
  pendiente: "Leyendo la actividad…",
  fallida: "Sin datos: no se ha podido leer la actividad.",
};

export const DURA_LUZ_MS = 8_000;
export const MAX_VISTOS = 50;
const VIEJO_MS = 120_000; // al reconectar llega lo atrasado: se apunta, pero no se enciende como si pasara ahora

/** Suma eventos a los ya vistos: sin repetir, el mas nuevo primero y con tope. */
export function sumar(vistos: Visto[], nuevos: Evento[], ahora: number): Visto[] {
  const ids = new Set(vistos.map((v) => v.evento.id));
  const frescos: Visto[] = [];
  for (const evento of nuevos) {
    if (ids.has(evento.id)) continue;
    ids.add(evento.id);
    const viejo = ahora - Date.parse(evento.ts) > VIEJO_MS;
    frescos.push({ evento, luz: viejo ? 0 : ahora });
  }
  if (frescos.length === 0) return vistos;
  return [...frescos, ...vistos].sort((a, b) => b.evento.id - a.evento.id).slice(0, MAX_VISTOS);
}

export const claveArista = (de: string, a: string) => `${de}->${a}`;

export interface Luces {
  piezas: Map<string, Evento>; // la pieza y lo ultimo que la ha encendido
  conexiones: Map<string, Evento>;
  encendidos: Evento[]; // lo que las enciende, de lo mas nuevo a lo mas viejo
  apagado: number | null; // cuando se apaga la primera (ms), para volver a pintar entonces
}

export function luces(vistos: Visto[], ahora: number): Luces {
  const piezas = new Map<string, Evento>();
  const conexiones = new Map<string, Evento>();
  let apagado: number | null = null;
  const encendidos: Evento[] = [];
  for (const { evento, luz } of vistos) {
    const fin = luz + DURA_LUZ_MS;
    if (fin <= ahora) continue;
    apagado = apagado === null ? fin : Math.min(apagado, fin);
    encendidos.push(evento);
    if (!piezas.has(evento.origen)) piezas.set(evento.origen, evento);
    if (evento.destino === undefined) continue;
    if (!piezas.has(evento.destino)) piezas.set(evento.destino, evento);
    const clave = claveArista(evento.origen, evento.destino);
    if (!conexiones.has(clave)) conexiones.set(clave, evento);
  }
  return { piezas, conexiones, encendidos, apagado };
}

export const CAPA_SIN_DECLARAR = "sin-declarar";
const MAX_SIN_DECLARAR = 30;

/** Las piezas con actividad que no estan en el manifiesto. */
export function sinDeclarar(mapa: Pick<Mapa, "nodos">, resumen: Resumen | null, vistos: Visto[]): string[] {
  const declaradas = new Set(mapa.nodos.map((n) => n.id));
  const activas = [
    ...(resumen?.piezas ?? []).map((p) => p.id),
    ...vistos.flatMap(({ evento: e }) => (e.destino === undefined ? [e.origen] : [e.origen, e.destino])),
  ];
  return [...new Set(activas)].filter((id) => !declaradas.has(id)).sort();
}

/** El mapa con una columna mas para las piezas que faltan por declarar, para que se vean y no se pierdan. */
export function conSinDeclarar(mapa: Mapa, faltan: string[]): Mapa {
  if (faltan.length === 0) return mapa;
  const orden = Math.max(...mapa.capas.map((c) => c.orden)) + 1;
  const nodos: Nodo[] = faltan.slice(0, MAX_SIN_DECLARAR).map((id) => ({
    id,
    nombre: id,
    capa: CAPA_SIN_DECLARAR,
    tipo: "sin declarar",
    fase: mapa.fases[0],
    dueno: "sin datos",
    riesgo: "sin datos",
    ejecuta: "sin datos",
    identidad: "sin datos",
    donde: "sin datos",
    existe: true,
    estado: "desconocido",
  }));
  return { ...mapa, capas: [...mapa.capas, { id: CAPA_SIN_DECLARAR, orden, nombre: "Faltan por declarar" }], nodos: [...mapa.nodos, ...nodos] };
}

/** Conexiones encendidas que el manifiesto no tiene: se dibujan solo mientras dura su luz. */
export function conexionesSinDeclarar(aristas: Arista[], visibles: Set<string>, l: Luces): Evento[] {
  const declaradas = new Set(aristas.map((a) => claveArista(a.de, a.a)));
  return [...l.conexiones].filter(([clave, e]) => !declaradas.has(clave) && visibles.has(e.origen) && visibles.has(e.destino!)).map(([, e]) => e);
}

// ---------- en palabras ----------

export const SIN_DATOS = "sin datos";

/** Dolares estimados. Los muy pequenos conservan dos cifras, para que no parezcan cero. */
export function dolares(valor: number | null | undefined): string {
  if (valor === null || valor === undefined) return SIN_DATOS;
  const decimales = valor === 0 ? 0 : valor >= 1 ? 2 : Math.min(6, Math.max(2, 1 - Math.floor(Math.log10(valor))));
  return `${valor.toLocaleString("es-ES", { minimumFractionDigits: Math.min(decimales, 2), maximumFractionDigits: decimales })} $`;
}

export function duracion(ms: number): string {
  if (ms < 1000) return `${ms} ms`;
  if (ms < 60_000) return `${(ms / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} s`;
  return `${Math.round(ms / 60_000)} min`;
}

export function cantidad(n: number | null): string {
  if (n === null) return SIN_DATOS;
  if (n < 1000) return String(n);
  const [valor, unidad] = n < 1_000_000 ? [n / 1000, "mil"] : [n / 1_000_000, "M"];
  return `${valor.toLocaleString("es-ES", { maximumFractionDigits: valor < 10 ? 1 : 0 })} ${unidad}`;
}

export function haceCuanto(ts: string, ahora: number): string {
  const s = Math.max(0, Math.round((ahora - Date.parse(ts)) / 1000));
  if (!Number.isFinite(s)) return SIN_DATOS;
  if (s < 5) return "ahora";
  if (s < 60) return `hace ${s} s`;
  if (s < 3600) return `hace ${Math.floor(s / 60)} min`;
  if (s < 86_400) return `hace ${Math.floor(s / 3600)} h`;
  return `hace ${Math.floor(s / 86_400)} d`;
}

/** Que ha pasado, en una frase que se entiende sin saber programar. */
export function frase(e: Evento, nombre: (id: string) => string): string {
  const quien = nombre(e.origen);
  const aQuien = e.destino === undefined ? null : nombre(e.destino);
  const tarea = e.issue !== undefined ? `la tarea #${e.issue}` : null;
  switch (e.tipo) {
    case "llamada":
      return aQuien ? `${quien} usa ${aQuien}` : `${quien} usa una herramienta`;
    case "modelo":
      return aQuien ? `${quien} pregunta a un modelo a través de ${aQuien}` : `${quien} pregunta a un modelo`;
    case "sesion-inicio":
      return `${quien} empieza a trabajar${tarea ? ` en ${tarea}` : ""}`;
    case "sesion-fin":
      return `${quien} termina${tarea ? ` con ${tarea}` : ""}`;
    case "reclamacion":
      return `${quien} se queda con ${tarea ?? "una tarea"}`;
    case "despliegue": {
      const [repo, sha] = (e.despliegue ?? "").split("@");
      return `${quien} pone en marcha ${repo || SIN_DATOS}${sha ? ` (versión ${sha})` : ""}${aQuien ? ` en ${aQuien}` : ""}`;
    }
    case "github":
      return `${quien} se mueve en GitHub${e.pr !== undefined ? `, en el PR #${e.pr}` : tarea ? `, en ${tarea}` : ""}`;
    default:
      return aQuien ? `${quien} y ${aQuien}` : quien;
  }
}

const FINAL: Record<string, string> = { error: "ha fallado", rechazado: "no se le ha dejado", cancelado: "se ha cancelado" };

/** Como acabo, solo si no fue bien. */
export function final(e: Evento): string | null {
  return e.resultado === undefined ? null : (FINAL[e.resultado] ?? null);
}

/** Con que motor, con que modelo y cuanto. null si el evento no tiene nada que ver con un modelo. */
export function gasto(e: Evento): { motor: string; modelo: string; coste: string } | null {
  if (e.motor === undefined && e.modelo === undefined && e.coste_estimado === undefined) return null;
  return { motor: e.motor ?? SIN_DATOS, modelo: e.modelo ?? SIN_DATOS, coste: dolares(e.coste_estimado) };
}

/** El coste cuando va sin su titulo al lado: que se entienda solo. */
export const costeSuelto = (coste: string, estimado = "estimado") => (coste === SIN_DATOS ? "coste sin datos" : `${coste} ${estimado}`);
