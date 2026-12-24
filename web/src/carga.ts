// La lectura del mapa: la primera, que insiste hasta que sale, y las de despues, que lo mantienen al dia.
//
// - Mientras no hay mapa se vuelve a pedir cada 10 segundos; con mapa, cada minuto.
// - Una lectura que no contesta se da por perdida a los 20 segundos: si no, dejaria de insistir.
// - Lo que falla se cuenta en palabras de quien mira. El detalle tecnico va a la consola del navegador.

import type { Mapa } from "./modelo";

export const REINTENTO_MS = 10_000;
export const REFRESCO_MS = 60_000;
export const PLAZO_MS = 20_000;

/** Por que no hay mapa nuevo: no se llega al servicio, el servicio aun no lo tiene, o contesta otra cosa. */
export type Fallo = "sin-conexion" | "sin-mapa" | "respuesta";

export const NOMBRE_FALLO: Record<Fallo, string> = {
  "sin-conexion": "No hay conexión con el servicio.",
  "sin-mapa": "El servicio todavía no ha podido leer los datos.",
  respuesta: "El servicio ha contestado con un error.",
};

export interface Avisos {
  /** Empieza una lectura. */
  leyendo(): void;
  mapa(m: Mapa): void;
  fallo(f: Fallo): void;
}

export type Pedir = (url: string, opciones: { cache: "no-store"; signal: AbortSignal }) => Promise<{ ok: boolean; status: number; json(): Promise<unknown> }>;

export interface Cargador {
  /** Lee ya, sin esperar al siguiente turno. */
  reintentar(): void;
  cerrar(): void;
}

export function crearCargador(avisos: Avisos, pedir: Pedir = (url, opciones) => fetch(url, opciones)): Cargador {
  let cerrado = false;
  let leyendo = false;
  let hayMapa = false;
  let turno: ReturnType<typeof setTimeout> | undefined;
  let corte: AbortController | undefined;

  async function pedirMapa(signal: AbortSignal): Promise<Mapa | Fallo> {
    let r;
    try {
      r = await pedir("/api/mapa", { cache: "no-store", signal });
    } catch (e) {
      console.warn("no se llega a /api/mapa:", e);
      return "sin-conexion";
    }
    if (!r.ok) {
      console.warn("/api/mapa responde", r.status);
      return r.status === 503 ? "sin-mapa" : "respuesta";
    }
    try {
      return (await r.json()) as Mapa;
    } catch (e) {
      console.warn("/api/mapa no se entiende:", e);
      return signal.aborted ? "sin-conexion" : "respuesta";
    }
  }

  async function leer(): Promise<void> {
    if (cerrado || leyendo) return;
    leyendo = true;
    clearTimeout(turno);
    avisos.leyendo();
    corte = new AbortController();
    const plazo = setTimeout(() => corte?.abort(), PLAZO_MS);
    const r = await pedirMapa(corte.signal);
    clearTimeout(plazo);
    leyendo = false;
    if (cerrado) return;
    if (typeof r === "string") avisos.fallo(r);
    else {
      hayMapa = true;
      avisos.mapa(r);
    }
    turno = setTimeout(leer, hayMapa ? REFRESCO_MS : REINTENTO_MS);
  }

  void leer();
  return {
    reintentar: () => void leer(),
    cerrar() {
      cerrado = true;
      clearTimeout(turno);
      corte?.abort();
    },
  };
}
