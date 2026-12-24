import { useEffect, useState } from "react";
import { conectar, type Situacion } from "./conexion";
import { sumar, type Evento, type Lectura, type Resumen, type Visto } from "./vivo";

export interface EnVivo {
  situacion: Situacion;
  cortadoDesde: Date | null;
  vistos: Visto[];
  resumen: Resumen | null;
  error: string | null;
  lectura: Lectura;
}

const NADA: EnVivo = { situacion: "conectando", cortadoDesde: null, vistos: [], resumen: null, error: null, lectura: "pendiente" };
const JUNTAR_MS = 120; // una rafaga se pinta de una vez, no evento a evento

/** Lo que pasa en directo, o null si el servicio no tiene recolector. */
export function useEnVivo(activo: boolean): EnVivo | null {
  const [vivo, setVivo] = useState<EnVivo>(NADA);
  useEffect(() => {
    if (!activo) return;
    let cola: Evento[] = [];
    let pintar: ReturnType<typeof setTimeout> | undefined;
    const conexion = conectar({
      situacion: (situacion) =>
        setVivo((v) => ({ ...v, situacion, cortadoDesde: situacion === "cortado" ? (v.cortadoDesde ?? new Date()) : null })),
      eventos: (nuevos) => {
        cola.push(...nuevos);
        pintar ??= setTimeout(() => {
          const juntos = cola;
          cola = [];
          pintar = undefined;
          setVivo((v) => ({ ...v, vistos: sumar(v.vistos, juntos, Date.now()) }));
        }, JUNTAR_MS);
      },
      // Si no se puede leer, se queda el resumen anterior: el panel ya dice que hay un problema.
      resumen: (r, error) => setVivo((v) => (r ? { ...v, resumen: r, error, lectura: "bien", vistos: sumar(v.vistos, r.recientes, Date.now()) } : { ...v, error, lectura: "fallida" })),
    });
    const alVolver = () => document.visibilityState === "visible" && conexion.comprobar();
    document.addEventListener("visibilitychange", alVolver);
    return () => {
      conexion.cerrar();
      clearTimeout(pintar);
      document.removeEventListener("visibilitychange", alVolver);
    };
  }, [activo]);
  return activo ? vivo : null;
}
