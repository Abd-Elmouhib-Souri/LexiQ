"""Compatibilité Python 3.10 de DS3 (revue DS1 de la PR #123).

Le poste local DS1/OCR tourne en Python 3.10.5 ; `pipeline` importe tous les lecteurs au chargement : une seule
construction de Python 3.11 ou plus (par exemple `from datetime import UTC`) bloque tout le service, PDF et images
compris. Ce module vérifie :
- que chaque fichier de DS3 se lit avec la grammaire de Python 3.10 (`ast.parse(..., feature_version=(3, 10))`) ;
- qu'aucun nom ajouté à la bibliothèque standard en 3.11 ou plus n'est importé (liste ci-dessous) ;
- si `DS3_PYTHON310` donne le chemin d'un Python 3.10 avec les dépendances du projet, que
  `import src.document_intelligence.service` y réussit (le poste de démonstration le fait avec son propre Python).
"""

from __future__ import annotations

import ast
import os
import subprocess
from pathlib import Path

import pytest

DS3_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = DS3_DIR.parents[1]
SOURCES = sorted(p for p in DS3_DIR.rglob("*.py") if "__pycache__" not in p.parts)

# Noms de la bibliothèque standard apparus en Python 3.11 ou plus, que DS3 ne doit pas importer.
NEWER_NAMES = {
    "datetime": {"UTC"},
    "typing": {"Self", "LiteralString", "Never", "NotRequired", "Required", "assert_type", "reveal_type",
               "dataclass_transform", "TypeVarTuple", "Unpack", "override", "TypeAliasType", "ReadOnly", "TypeIs"},
    "enum": {"StrEnum", "verify", "member", "nonmember", "property", "global_enum", "EnumCheck", "ReprEnum"},
}
NEWER_MODULES = {"tomllib", "wsgiref.types"}


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


@pytest.mark.parametrize("path", SOURCES, ids=_rel)
def test_source_parses_with_python_310_grammar(path: Path) -> None:
    ast.parse(path.read_text(encoding="utf-8"), filename=str(path), feature_version=(3, 10))


def test_no_standard_library_name_newer_than_python_310() -> None:
    found: list[str] = []
    for path in SOURCES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                newer = NEWER_NAMES.get(node.module, set()) & {alias.name for alias in node.names}
                if newer or node.module in NEWER_MODULES:
                    found.append(f"{_rel(path)}:{node.lineno} from {node.module} import {sorted(newer)}")
            elif isinstance(node, ast.Import):
                found += [f"{_rel(path)}:{node.lineno} import {a.name}" for a in node.names if a.name in NEWER_MODULES]
            elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                  and node.attr in NEWER_NAMES.get(node.value.id, set())):
                found.append(f"{_rel(path)}:{node.lineno} {node.value.id}.{node.attr}")
    assert found == []


@pytest.mark.skipif(not os.environ.get("DS3_PYTHON310"), reason="DS3_PYTHON310 non défini (Python 3.10 du poste)")
def test_service_imports_under_python_310() -> None:
    python = os.environ["DS3_PYTHON310"]
    version = subprocess.run([python, "-c", "import sys; print(sys.version_info[:2])"], capture_output=True,
                             text=True, timeout=60, check=True).stdout.strip()
    assert version == "(3, 10)", version
    proc = subprocess.run([python, "-X", "utf8", "-c", "import src.document_intelligence.service"],
                          cwd=REPO_ROOT, capture_output=True, text=True, timeout=120, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
