"""Only import the selected adapters, including in the separate assertion interpreter."""

from importlib import import_module
from pathlib import Path
from core.files import read


def adapter(name, binding=None):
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
    lock = read(path)
    if binding is not None:
        if "corpus" in binding and name != "browsecomp":
            raise ValueError("unexpected corpus")
        if not binding.keys() <= {"pool_index", "cases", "source_sha256", "corpus"}:
            raise ValueError("unknown binding")
        from core.files import sha

        if sha(path.read_bytes()) != binding["source_sha256"]:
            raise ValueError("adapter source drift")
        if "cases" in binding and ("cases" in lock or not hasattr(mod, "image")):
            raise ValueError("unexpected image override")
        lock = {**lock, **binding}
    return mod, lock, backend
