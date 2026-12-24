// El foco al abrir y cerrar la ficha: con el teclado entra en ella, y al cerrarla vuelve a lo que la abrio.
//
// Lo que la abrio se guarda como un selector y no como el elemento: al abrir la ficha el panel se desmonta y, al
// cerrarla, sus botones son otros. Los de la lista se reconocen por el evento y el sitio que ocupan en su frase; si
// ese evento ya no esta en la lista, el foco va al titulo del panel y no al boton de otro evento.

export const FICHA = ".detalle";
export const TITULO_PANEL = "#titulo-panel";
const TITULO_WEB = "header h1"; // sin recolector no hay panel

export const marcaBoton = (evento: number, sitio: number): string => `${evento}-${sitio}`;

export const selectorPieza = (id: string): string => `.react-flow__node-pieza[data-id="${id}"]`;
export const selectorBoton = (marca: string): string => `[data-abre="${marca}"]`;

/** Un clic que no viene de un raton ni de un dedo: Enter o Espacio en un boton, o un lector de pantalla. */
export const conTeclado = (clic: { detail: number }): boolean => clic.detail === 0;

/** Donde se intenta dejar el foco al cerrar, por orden. */
export const alCerrar = (abierta: string | null): string[] => [...(abierta ? [abierta] : []), TITULO_PANEL, TITULO_WEB];

type Documento = Pick<Document, "querySelector">;

/**
 * Pone el foco en el primero que exista. Con el raton o el dedo no se desplaza la pagina ni se pinta el borde del foco.
 */
export function enfocar(selectores: string[], teclado: boolean, doc: Documento = document): boolean {
  for (const s of selectores) {
    const el = doc.querySelector<HTMLElement>(s);
    if (!el) continue;
    el.focus((teclado ? {} : { preventScroll: true, focusVisible: false }) as FocusOptions);
    return true;
  }
  return false;
}
