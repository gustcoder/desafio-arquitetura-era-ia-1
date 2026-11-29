"""Mede acoplamento (Ca, Ce, I, A, D) dos módulos de um pacote Python e desenha o gráfico A × I.

Uso:
    python metrics/coupling.py <caminho de app/helpdesk> <nome>

Grava metrics/results/<nome>.csv e metrics/results/<nome>.svg. Só usa a biblioteca padrão.

A régua (requisito 3 do desafio, fixa):
- Componente: cada módulo .py do pacote, inclusive em subpastas, identificado pelo caminho com
  pontos relativo à raiz do pacote (ex.: adapters.gateway), exceto os __init__.py.
- Dependência: um import, relativo ou absoluto, que resolve para outro componente. Bibliotecas
  externas e da biblioteca padrão não contam. Cada componente importado conta uma vez.
- Ca: quantos componentes importam este. Ce: quantos componentes este importa.
- I = Ce / (Ce + Ca), ou 0 quando os dois são zero.
- A = classes abstratas (que herdam de typing.Protocol ou abc.ABC) / total de classes do módulo,
  ou 0 quando o módulo não tem classes.
- D = |A + I - 1|. Arredondamento de 2 casas (meio para cima) na saída.
"""

import ast
import csv
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

RESULTS_DIR = Path(__file__).parent / "results"
ABSTRACT_BASES = {"Protocol", "typing.Protocol", "ABC", "abc.ABC"}


def discover(root: Path) -> dict[str, Path]:
    """component -> arquivo, para todo .py do pacote exceto __init__.py."""
    components = {}
    for path in sorted(root.rglob("*.py")):
        if path.name == "__init__.py" or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root).with_suffix("")
        components[".".join(rel.parts)] = path
    return components


def package_of(component: str, path: Path) -> list[str]:
    """Partes do pacote que contém o módulo (relativas à raiz)."""
    return component.split(".")[:-1]


def resolve_from(node: ast.ImportFrom, current_pkg: list[str], root_name: str) -> list[str] | None:
    """Base absoluta (relativa à raiz do pacote) de um `from X import ...`, ou None se externo."""
    if node.level:
        if node.level - 1 > len(current_pkg):
            return None
        base = current_pkg[: len(current_pkg) - (node.level - 1)]
        return base + (node.module.split(".") if node.module else [])
    if not node.module:
        return None
    parts = node.module.split(".")
    if parts[0] != root_name:
        return None
    return parts[1:]


def dependencies(component: str, path: Path, components: dict[str, Path], root_name: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    current_pkg = package_of(component, path)
    deps: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == root_name:
                    target = ".".join(parts[1:])
                    if target in components:
                        deps.add(target)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_from(node, current_pkg, root_name)
            if base is None:
                continue
            for alias in node.names:
                as_module = ".".join(base + [alias.name])
                if as_module in components:          # from . import config
                    deps.add(as_module)
                elif ".".join(base) in components:   # from .schemas import TicketInput
                    deps.add(".".join(base))
    deps.discard(component)
    return deps


def base_name(expr: ast.expr) -> str:
    if isinstance(expr, ast.Subscript):          # Protocol[T]
        expr = expr.value
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return f"{base_name(expr.value)}.{expr.attr}"
    return ""


def abstractness(path: Path) -> float:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    if not classes:
        return 0.0
    abstract = sum(1 for c in classes if any(base_name(b) in ABSTRACT_BASES for b in c.bases))
    return abstract / len(classes)


def r2(value: float) -> str:
    return str(Decimal(repr(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def measure(root: Path) -> list[dict]:
    root = root.resolve()
    components = discover(root)
    efferent = {c: dependencies(c, p, components, root.name) for c, p in components.items()}
    rows = []
    for c, path in components.items():
        ce = len(efferent[c])
        ca = sum(1 for other, deps in efferent.items() if c in deps)
        i = ce / (ce + ca) if ce + ca else 0.0
        a = abstractness(path)
        d = abs(a + i - 1)
        rows.append({"component": c, "ca": ca, "ce": ce, "i": i, "a": a, "d": d})
    return rows


def write_csv(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["component", "ca", "ce", "i", "a", "d"])
        for r in rows:
            writer.writerow([r["component"], r["ca"], r["ce"], r2(r["i"]), r2(r["a"]), r2(r["d"])])


def write_svg(rows: list[dict], name: str, path: Path) -> None:
    size, pad = 520, 70
    span = size - 2 * pad

    def x(i):
        return pad + i * span

    def y(a):
        return size - pad - a * span

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size + 220}" height="{size}" '
        f'font-family="sans-serif" font-size="12">',
        f'<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{pad}" y="30" font-size="16" font-weight="bold">A × I — {name}</text>',
        # zona de dor (A < 0,5, I < 0,5, D ≥ 0,5) e zona de inutilidade
        f'<polygon points="{x(0)},{y(0)} {x(0.5)},{y(0)} {x(0)},{y(0.5)}" fill="#f8d7da"/>',
        f'<text x="{x(0.03)}" y="{y(0.12)}" fill="#a12">zona de dor</text>',
        f'<polygon points="{x(1)},{y(1)} {x(0.5)},{y(1)} {x(1)},{y(0.5)}" fill="#fff3cd"/>',
        f'<text x="{x(0.72)}" y="{y(0.95)}" fill="#856404">zona de inutilidade</text>',
        f'<rect x="{pad}" y="{pad}" width="{span}" height="{span}" fill="none" stroke="#333"/>',
        f'<line x1="{x(0)}" y1="{y(1)}" x2="{x(1)}" y2="{y(0)}" stroke="#2a6" stroke-width="2" '
        f'stroke-dasharray="6 4"/>',
        f'<text x="{x(0.52)}" y="{y(0.52)}" fill="#2a6">Main Sequence (A + I = 1)</text>',
        f'<text x="{x(0.5)}" y="{size - 25}" text-anchor="middle">I (instabilidade)</text>',
        f'<text x="20" y="{y(0.5)}" text-anchor="middle" transform="rotate(-90 20 {y(0.5)})">'
        f'A (abstração)</text>',
    ]
    for t in (0, 0.25, 0.5, 0.75, 1):
        out.append(f'<text x="{x(t)}" y="{y(0) + 16}" text-anchor="middle">{t}</text>')
        out.append(f'<text x="{pad - 8}" y="{y(t) + 4}" text-anchor="end">{t}</text>')

    groups: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        groups.setdefault((r2(r["i"]), r2(r["a"])), []).append(r["component"])
    legend_y = pad
    for n, ((i, a), names) in enumerate(sorted(groups.items())):
        cx, cy = x(float(i)), y(float(a))
        out.append(f'<circle cx="{cx}" cy="{cy}" r="6" fill="#246" fill-opacity="0.8"/>')
        out.append(f'<text x="{cx + 8}" y="{cy - 8}" font-weight="bold">{n + 1}</text>')
        out.append(f'<text x="{size + 10}" y="{legend_y}"><tspan font-weight="bold">{n + 1}</tspan> '
                   f'(I={i}, A={a})</text>')
        legend_y += 15
        for comp in names:
            out.append(f'<text x="{size + 24}" y="{legend_y}">{comp}</text>')
            legend_y += 14
        legend_y += 4
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    root, name = Path(argv[1]), argv[2]
    if not root.is_dir():
        print(f"pasta não encontrada: {root}", file=sys.stderr)
        return 2
    rows = measure(root)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    write_csv(rows, RESULTS_DIR / f"{name}.csv")
    write_svg(rows, name, RESULTS_DIR / f"{name}.svg")
    print((RESULTS_DIR / f"{name}.csv").read_text(encoding="utf-8"), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
