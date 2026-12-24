// La conexion con el recolector: lee /estado, sigue /flujo y vuelve sola cuando se corta.
//
// - Empieza con /estado, que trae lo reciente y el id por el que va, y sigue /flujo justo desde ahi:
//   entre lo uno y lo otro no se pierde nada.
// - El servicio manda algo cada 15 segundos. Con 45 sin nada, la conexion esta muerta aunque el movil no lo
//   diga (pasa al volver de segundo plano): se cierra y se abre otra desde el ultimo id.
// - Las sumas son siempre las del servidor: con actividad, /estado se vuelve a pedir a los 5 segundos.

import type { Evento, Resumen } from "./vivo";

export const SILENCIO_MS = 45_000;
export const REPASO_MS = 5_000;
export const REPOSO_MS = 60_000;
export const ESPERAS_MS = [3_000, 10_000, 30_000, 60_000];

const SIN_RESUMEN = "no se puede leer el resumen";

export type Situacion = "conectando" | "en-vivo" | "cortado";

export interface Fuente {
  onopen: ((e: Event) => void) | null;
  onmessage: ((e: MessageEvent) => void) | null;
  onerror: ((e: Event) => void) | null;
  addEventListener(tipo: string, f: () => void): void;
  close(): void;
}

export interface Avisos {
  situacion(s: Situacion): void;
  eventos(nuevos: Evento[]): void;
  /** null si no se ha podido leer; `error` dice por que. */
  resumen(r: Resumen | null, error: string | null): void;
}

export interface Medios {
  abrir(url: string): Fuente;
  pedir(url: string): Promise<{ ok: boolean; json(): Promise<unknown> }>;
}

const MEDIOS: Medios = { abrir: (url) => new EventSource(url), pedir: (url) => fetch(url, { cache: "no-store" }) };

export interface Conexion {
  cerrar(): void;
  /** Al volver a la pestana: si lleva rato callada, se da por muerta ya. */
  comprobar(): void;
}

export function conectar(avisos: Avisos, medios: Medios = MEDIOS): Conexion {
  let cerrada = false;
  let fuente: Fuente | null = null;
  let ultimo: number | null = null;
  let fallos = 0;
  let ultimaSenal = Date.now();
  let reintento: ReturnType<typeof setTimeout> | undefined;
  let silencio: ReturnType<typeof setTimeout> | undefined;
  let repaso: ReturnType<typeof setTimeout> | undefined;
  let repasoEn = Infinity;
  let intento = 0; // si se empieza dos veces a la vez, solo sigue la ultima: la otra dejaria un flujo abierto de mas

  async function leerResumen(): Promise<boolean> {
    try {
      const r = await medios.pedir("/estado");
      const datos = (await r.json()) as Resumen;
      if (cerrada) return false;
      // Con un 503 no hay sumas: solo el motivo.
      avisos.resumen(r.ok ? datos : null, r.ok ? datos.error : (datos.error ?? SIN_RESUMEN));
      if (!r.ok) return false;
      ultimo ??= datos.ultimo_id;
      return true;
    } catch {
      if (!cerrada) avisos.resumen(null, SIN_RESUMEN);
      return false;
    }
  }

  function repasar(dentro: number): void {
    const cuando = Date.now() + dentro;
    if (cerrada || repasoEn <= cuando) return; // ya hay uno antes
    clearTimeout(repaso);
    repasoEn = cuando;
    repaso = setTimeout(async () => {
      repasoEn = Infinity;
      await leerResumen();
      repasar(REPOSO_MS);
    }, dentro);
  }

  function senal(): void {
    ultimaSenal = Date.now();
    clearTimeout(silencio);
    silencio = setTimeout(cortar, SILENCIO_MS);
  }

  function cortar(): void {
    if (cerrada) return;
    fuente?.close();
    fuente = null;
    clearTimeout(silencio);
    clearTimeout(reintento);
    avisos.situacion("cortado");
    reintento = setTimeout(empezar, ESPERAS_MS[Math.min(fallos, ESPERAS_MS.length - 1)]);
    fallos += 1;
  }

  async function empezar(): Promise<void> {
    if (cerrada) return;
    const este = ++intento;
    const leido = await leerResumen();
    if (cerrada || este !== intento) return;
    if (!leido || ultimo === null) return cortar();
    repasar(REPOSO_MS);
    const f = medios.abrir(`/flujo?desde=${ultimo}`);
    fuente = f;
    senal();
    f.onopen = () => {
      if (f !== fuente) return;
      fallos = 0;
      senal();
      avisos.situacion("en-vivo");
    };
    f.onmessage = (m) => {
      if (f !== fuente) return;
      senal();
      const evento = JSON.parse(m.data as string) as Evento;
      ultimo = evento.id;
      avisos.eventos([evento]);
      repasar(REPASO_MS);
    };
    f.addEventListener("latido", () => f === fuente && senal());
    // El navegador reintenta solo unos fallos y otros no. Se hace siempre aqui, para que sea igual en todos.
    f.onerror = () => f === fuente && cortar();
  }

  avisos.situacion("conectando");
  void empezar();
  return {
    cerrar() {
      cerrada = true;
      fuente?.close();
      [reintento, silencio, repaso].forEach(clearTimeout);
    },
    comprobar() {
      if (fuente && Date.now() - ultimaSenal > SILENCIO_MS) cortar();
      else if (!fuente && fallos > 0) {
        clearTimeout(reintento);
        void empezar();
      }
    },
  };
}
