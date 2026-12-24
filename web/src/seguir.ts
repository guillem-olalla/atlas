// El mapa sigue a la actividad: hacia donde se mueve y, sobre todo, cuando no se mueve. Todo puro menos el
// temporizador, que los tests adelantan a mano.
//
// - Se acerca a lo ultimo que se ha encendido, con la otra punta de su conexion, y suma otras piezas
//   encendidas mientras los nombres se sigan leyendo.
// - Si las dos puntas estan tan lejos que juntas no se leen, caben igual, y App.tsx les pone el nombre encima
//   a tamano fijo (`rotulo`).
// - No salta con cada evento: si lo ultimo ya se ve, se queda; si no, espera a que pase un rato desde el
//   movimiento anterior, y mas rato si lo que hay delante sigue encendido.
import { ALTO, ANCHO, type Posicion } from "./disposicion";
import type { Evento } from "./vivo";

export interface Vista {
  x: number;
  y: number;
  zoom: number;
}

export interface Lienzo {
  ancho: number;
  alto: number;
}

export type Posiciones = Map<string, Posicion>;

export const LEGIBLE = 0.75; // el nombre de una pieza mide 14 px: por debajo de esto no se lee
export const PAUSA_MS = 6_000; // entre un movimiento y el siguiente
export const CALMA_MS = 20_000; // lo mismo, cuando lo que hay delante sigue encendido
const LADO = 16;
export const BAJO = 400; // px de alto: en un mapa mas bajo (un movil) la etiqueta lleva solo el nombre
const TOLERANCIA = 2;

/** Las piezas de un evento: quien lo hace y, si la hay, la otra punta. */
export const puntas = (e: Evento): string[] => (e.destino === undefined || e.destino === e.origen ? [e.origen] : [e.origen, e.destino]);

interface Caja {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

/** Sitio para la etiqueta, encima o debajo de la pieza: con el modelo y el coste, o solo el nombre. */
export const hueco = (l: Lienzo): number => (l.alto < BAJO ? 38 : 76);

function caja(ids: string[], pos: Posiciones): Caja | null {
  const p = ids.flatMap((id) => pos.get(id) ?? []);
  if (p.length === 0) return null;
  return {
    x1: Math.min(...p.map((q) => q.x)),
    y1: Math.min(...p.map((q) => q.y)),
    x2: Math.max(...p.map((q) => q.x)) + ANCHO,
    y2: Math.max(...p.map((q) => q.y)) + ALTO,
  };
}

function zoomPara(c: Caja, l: Lienzo): number {
  return Math.min(1, (l.ancho - 2 * LADO) / (c.x2 - c.x1), (l.alto - 2 * hueco(l)) / (c.y2 - c.y1));
}

/** La vista que encuadra el primer grupo y todos los demas que quepan sin dejar de leerse. null si no hay nada que ver. */
export function encuadrar(grupos: string[][], pos: Posiciones, l: Lienzo): Vista | null {
  let ids: string[] = [];
  let c: Caja | null = null;
  for (const grupo of grupos) {
    const mas = caja([...ids, ...grupo], pos);
    if (!mas || (c && zoomPara(mas, l) < LEGIBLE)) continue;
    ids = [...ids, ...grupo];
    c = mas;
  }
  if (!c) return null;
  const zoom = zoomPara(c, l);
  if (!(zoom > 0)) return null; // un lienzo sin tamano todavia
  return {
    zoom,
    x: l.ancho / 2 - ((c.x1 + c.x2) / 2) * zoom,
    y: l.alto / 2 - ((c.y1 + c.y2) / 2) * zoom,
  };
}

/** Si un grupo ya esta entero a la vista y se lee, o todo lo grande que puede. */
export function seVe(ids: string[], pos: Posiciones, v: Vista, l: Lienzo): boolean {
  const c = caja(ids, pos);
  if (!c || v.zoom < Math.min(LEGIBLE, 0.95 * zoomPara(c, l))) return false;
  return (
    c.x1 * v.zoom + v.x >= -TOLERANCIA &&
    c.y1 * v.zoom + v.y >= -TOLERANCIA &&
    c.x2 * v.zoom + v.x <= l.ancho + TOLERANCIA &&
    c.y2 * v.zoom + v.y <= l.alto + TOLERANCIA
  );
}

/** El evento que lleva la etiqueta: el ultimo que se ve entero o, si ninguno se ve, el ultimo. */
export function rotulo(encendidos: Evento[], pos: Posiciones, v: Vista, l: Lienzo): Evento | null {
  return encendidos.find((e) => seVe(puntas(e), pos, v, l)) ?? encendidos[0] ?? null;
}

export interface Medios {
  vista(): Vista;
  lienzo(): Lienzo;
  mover(v: Vista): void;
}

export interface Seguidor {
  /** Lo encendido, de lo mas nuevo a lo mas viejo. `activo` es false si la persona ha cogido el mapa. */
  actualizar(grupos: string[][], pos: Posiciones, activo: boolean): void;
  /** Al pulsar «Seguir la actividad»: va ya, y si no hay nada encendido, a lo ultimo que paso. */
  reanudar(ultimo: string[]): void;
  /** El mapa se acaba de encuadrar entero por otra causa: la pausa hasta el siguiente movimiento empieza ahora. */
  esperar(): void;
  haMovido(): boolean;
  cerrar(): void;
}

export function crearSeguidor(medios: Medios): Seguidor {
  let grupos: string[][] = [];
  let pos: Posiciones = new Map();
  let activo = false;
  let movido = -Infinity; // cuando se movio por ultima vez, por su cuenta o no
  let seguido = false;
  let espera: ReturnType<typeof setTimeout> | undefined;

  function ir(a: string[][]): void {
    const v = encuadrar(a, pos, medios.lienzo());
    if (!v) return;
    movido = Date.now();
    seguido = true;
    medios.mover(v);
  }

  function revisar(): void {
    clearTimeout(espera);
    if (!activo) return;
    const visibles = grupos.filter((g) => g.some((id) => pos.has(id))); // las que un filtro esconde no cuentan
    if (visibles.length === 0) return;
    const delante = visibles.map((g) => seVe(g, pos, medios.vista(), medios.lienzo()));
    if (delante[0]) return;
    const falta = movido + (delante.includes(true) ? CALMA_MS : PAUSA_MS) - Date.now();
    if (falta > 0) espera = setTimeout(revisar, falta);
    else ir(visibles);
  }

  return {
    actualizar(nuevos, posiciones, sigue) {
      [grupos, pos, activo] = [nuevos, posiciones, sigue];
      revisar();
    },
    reanudar(ultimo) {
      activo = true;
      clearTimeout(espera);
      const hay = grupos.some((g) => g.some((id) => pos.has(id)));
      ir(hay ? grupos : [ultimo]);
    },
    esperar() {
      movido = Date.now();
    },
    haMovido: () => seguido,
    cerrar: () => clearTimeout(espera),
  };
}
