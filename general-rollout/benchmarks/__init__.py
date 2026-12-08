"""Only import the selected adapters, including in the separate assertion interpreter."""

from importlib import import_module
from pathlib import Path
from core.files import read


def adapter(name):
    if not name.isidentifier() or name.startswith("_") or not name.isascii():
        raise ValueError("invalid benchmark name")
    directory = Path(__file__).parent / name
    if directory.resolve() != directory or not directory.is_dir():
        raise ValueError("unknown benchmark")
    (path,) = (f for f in directory.glob("*.json") if f.name != "tools.json")
    module = "_matharena" if name in ("arxivmath", "apex") else name
    mod = import_module("." + module, __name__)
    backend = getattr(mod, "backend", "local")
    if backend not in ("local", "dind"):
        raise ValueError("invalid default backend")
    return mod, read(path), backend
