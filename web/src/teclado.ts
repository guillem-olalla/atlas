// Las teclas de la ficha: Enter y Espacio la abren desde la pieza que tiene el foco, y Escape la cierra.

export interface Tecla {
  key: string;
  altKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
}

const sola = (t: Tecla): boolean => !t.altKey && !t.ctrlKey && !t.metaKey;

export const abreFicha = (t: Tecla): boolean => sola(t) && (t.key === "Enter" || t.key === " ");

/** En un desplegable abierto, Escape es para cerrar el desplegable. */
export const cierraFicha = (t: Tecla, etiqueta: string | undefined): boolean => sola(t) && t.key === "Escape" && etiqueta !== "SELECT";
