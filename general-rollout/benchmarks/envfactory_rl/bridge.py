"""Pinned EnvFactory tools with per-session local state and reproducible replay."""
import ast, copy, hashlib, inspect, json, random, sys, uuid
from pathlib import Path
from functools import lru_cache
from types import SimpleNamespace
import pydantic
from urllib.parse import quote

BASE=Path(__file__).parent


class Registry:
    def __init__(self,*args,**kwargs):
        self.funcs={}

    def tool(self,*args,**kwargs):
        def bind(fn):
            self.funcs[fn.__name__]=fn
            return fn
        return bind


@lru_cache(maxsize=96)
def compile_server(code):
    # Source is the pinned publisher module. Neither task data nor model text is code.
    tree=ast.parse(code)
    supported={'typing','pydantic','uuid','time','re','datetime','random','copy','math','hashlib','base64','difflib','mcp.server.fastmcp'}
    supported.update({"glob", "platform", "tempfile"})
    # Some official modules include online tools alongside offline state operations.
    # Never import a network client on either the host or in the guest.
    tree.body = [
        node for node in tree.body
        if not (isinstance(node, ast.Import) and len(node.names) == 1
                and node.names[0].name in {"requests", "httpx"}
                and not node.names[0].asname)
    ]
    for node in ast.walk(tree):
        if isinstance(node,ast.ImportFrom) and node.module not in supported:
            raise ValueError('unsupported module')
        if isinstance(node,ast.Import) and any(a.name not in supported for a in node.names):
            raise ValueError('unsupported module')
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in ('eval','exec','open','__import__','compile'):
            raise ValueError('unsupported operation')
    tree.body=[n for n in tree.body if not (isinstance(n,ast.ImportFrom) and n.module=='mcp.server.fastmcp')]
    return compile(tree,'envfactory.py','exec',dont_inherit=True)


def server(code, offline=None):
    def unavailable(*args, **kwargs):
        if offline is not None:
            offline.append(True)
        raise ConnectionError("network is disabled")
    client = SimpleNamespace(get=unavailable, utils=SimpleNamespace(quote=quote))
    space=dict(FastMCP=Registry,__name__='envfactory',requests=client,httpx=client)
    exec(compile_server(code),space)
    return space['mcp'].funcs


def declarations(name,code):
    for short,fn in server(code).items():
        if short in ('load_scenario','save_scenario'):continue
        args={k:(p.annotation, ... if p.default is inspect.Parameter.empty else p.default) for k,p in inspect.signature(fn).parameters.items()}
        params=pydantic.create_model('Parameters',**args).model_json_schema()
        yield dict(name=name+'__'+short,description=inspect.getdoc(fn) or short,parameters=params)


def encode(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False,default=str)


def invoke(code,state,short,args):
    if short in ('load_scenario','save_scenario'):raise ValueError('private method')
    offline = []
    fs=server(code, offline)
    fs['load_scenario'](copy.deepcopy(state))
    if short not in fs:raise ValueError('unknown tool')
    initial=random.getstate()
    old=uuid.uuid4
    try:
        random.seed(hashlib.sha256(encode([state,short,args]).encode()).digest())
        uuid.uuid4=lambda:uuid.UUID(int=random.getrandbits(128),version=4)
        try:
            out=fs[short](**copy.deepcopy(args))
            if offline:
                raise ConnectionError("network is disabled")
            updated=fs['save_scenario']()
            return encode(out),json.loads(encode(updated)),True
        except Exception as exc:
            return encode(dict(error=type(exc).__name__,message=str(exc)[:600])),state,False
    finally:
        uuid.uuid4=old
        random.setstate(initial)


def main(action):
    config=json.loads((BASE/'scenario.json').read_bytes())
    current=BASE/'state.json'
    if action=='init':
        current.write_text(encode(config['initial']))
        return
    name,short=action.split('__',1)
    state=json.loads(current.read_bytes())
    out,state[name],_=invoke(config['servers'][name],state[name],short,json.load(sys.stdin))
    temp=current.with_suffix('.tmp')
    temp.write_text(encode(state))
    temp.replace(current)
    print(out,end='')


if __name__=='__main__':
    main(sys.argv[1])
