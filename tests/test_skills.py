"""Las skills de .agents/skills/ son copias de terceros fijadas a un commit: aqui no se editan.

Cada skill se copia sin cambios desde un commit de su repo de origen, con su licencia al lado, y
AGENTS.md cita ese commit. Para cambiarla se copia de nuevo desde otro commit, en su propio PR, y se
actualizan a la vez este test y AGENTS.md.

Claude Code solo busca skills en .claude/skills/: ahi va una copia identica, que tampoco se edita.
"""
import hashlib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SKILLS = RAIZ / ".agents" / "skills"
COPIA = RAIZ / ".claude" / "skills"

# skill -> repo de origen, commit fijado y sha256 de cada archivo copiado
FIJADAS = {
    "frontend-design": {
        "origen": "anthropics/skills",
        "commit": "c82f95bc9d46711013adb11f692bcd915f559ce0",
        "archivos": {
            "SKILL.md": "d91970639e9f5c37682ac7ab60094d35f1c7c1f38d731bd56396563aee10c1d3",
            "LICENSE.txt": "0d542e0c8804e39aa7f37eb00da5a762149dc682d7829451287e11b938e94594",
        },
    },
}


def _sha256(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def test_solo_hay_skills_fijadas():
    presentes = sorted(p.name for p in SKILLS.iterdir() if p.is_dir())
    assert presentes == sorted(FIJADAS)


def test_cada_skill_es_la_copia_exacta_del_commit_fijado():
    for nombre, fijada in FIJADAS.items():
        carpeta = SKILLS / nombre
        archivos = sorted(str(p.relative_to(carpeta)) for p in carpeta.rglob("*") if p.is_file())
        assert archivos == sorted(fijada["archivos"]), nombre
        for archivo, esperado in fijada["archivos"].items():
            assert _sha256(carpeta / archivo) == esperado, f"{nombre}/{archivo} no es la copia fijada"


def _contenido(carpeta: Path) -> dict[str, bytes]:
    return {p.relative_to(carpeta).as_posix(): p.read_bytes() for p in carpeta.rglob("*") if p.is_file()}


def test_la_copia_para_claude_code_es_identica():
    original, copia = _contenido(SKILLS), _contenido(COPIA)
    assert original
    assert copia == original, "copia .agents/skills/ entera en .claude/skills/"


def test_cada_skill_lleva_su_licencia():
    for nombre in FIJADAS:
        carpeta = SKILLS / nombre
        cabecera = (carpeta / "SKILL.md").read_text(encoding="utf-8").split("---")[1]
        assert f"name: {nombre}" in cabecera
        assert "license:" in cabecera
        assert (carpeta / "LICENSE.txt").read_text(encoding="utf-8").lstrip().startswith("Apache License")


def test_agents_md_cita_cada_skill_con_su_origen_y_su_commit():
    agents = (RAIZ / "AGENTS.md").read_text(encoding="utf-8")
    for nombre, fijada in FIJADAS.items():
        assert f".agents/skills/{nombre}/" in agents
        assert fijada["origen"] in agents
        assert fijada["commit"] in agents
