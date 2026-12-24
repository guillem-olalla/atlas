import { describe, expect, it } from "vitest";
import { abreFicha, cierraFicha, type Tecla } from "./teclado";

const t = (key: string, extra: Partial<Tecla> = {}): Tecla => ({ key, altKey: false, ctrlKey: false, metaKey: false, ...extra });

describe("teclas de la ficha", () => {
  it("Enter y Espacio la abren; ninguna otra", () => {
    expect(["Enter", " ", "Escape", "Tab", "a", "ArrowDown"].filter((k) => abreFicha(t(k)))).toEqual(["Enter", " "]);
  });
  it("Escape la cierra, menos en un desplegable, que es suyo", () => {
    expect(cierraFicha(t("Escape"), "BODY")).toBe(true);
    expect(cierraFicha(t("Escape"), undefined)).toBe(true);
    expect(cierraFicha(t("Escape"), "SELECT")).toBe(false);
    expect(cierraFicha(t("Enter"), "BODY")).toBe(false);
  });
  it("con Alt, Control o Cmd son atajos del navegador", () => {
    for (const m of ["altKey", "ctrlKey", "metaKey"]) {
      expect(abreFicha(t("Enter", { [m]: true }))).toBe(false);
      expect(cierraFicha(t("Escape", { [m]: true }), "BODY")).toBe(false);
    }
  });
});
