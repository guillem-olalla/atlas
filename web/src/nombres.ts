// Nombres cortos para el panel y las etiquetas. El manifiesto lleva a veces una frase entera en el nombre; el
// completo se ve al abrir la pieza.

export const LARGO_CORTO = 26;
const LARGO_REPETIDO = 44;

function cortar(texto: string, largo: number): string {
  if (texto.length <= largo) return texto;
  const trozo = texto.slice(0, largo - 1);
  const espacio = trozo.lastIndexOf(" ");
  return `${trozo.slice(0, espacio >= largo / 3 ? espacio : undefined).replace(/[\s,;:(]+$/, "")}…`;
}

/** Lo que va antes del parentesis, los dos puntos o la coma y, si aun es largo, hasta la ultima palabra que cabe. */
export function corto(nombre: string): string {
  const principio = nombre.split(/ \(|[:;,] /)[0].trim();
  return cortar(principio || nombre.trim(), LARGO_CORTO);
}

/** id -> nombre corto. Dos piezas no se quedan con el mismo: a las que coinciden se les deja mas, o su id. */
export function nombresCortos(nodos: { id: string; nombre: string }[]): Map<string, string> {
  const cuenta = (xs: string[]) => xs.reduce((m, x) => m.set(x, (m.get(x) ?? 0) + 1), new Map<string, number>());
  const cortos = nodos.map((n) => corto(n.nombre));
  const veces = cuenta(cortos);
  const largos = nodos.map((n, i) => (veces.get(cortos[i]) === 1 ? cortos[i] : cortar(n.nombre.trim(), LARGO_REPETIDO)));
  const otraVez = cuenta(largos);
  return new Map(nodos.map((n, i) => [n.id, otraVez.get(largos[i]) === 1 ? largos[i] : n.id]));
}
