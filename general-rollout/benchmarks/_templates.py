import ast, re, warnings
from .material import checked


def template(src, lock, name, key):
    data = checked(src / name, lock[name]["sha256"]).decode()
    if name == "README.md":
        (match,) = re.findall("^" + key + r' = """(.*?)"""', data, re.S | re.M)
        return match
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(data)
    (value,) = [
        ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == key for t in n.targets)
    ]
    return value
