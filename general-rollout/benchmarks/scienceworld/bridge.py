"""One offline simulator per solve. Only expose the simulator's step interface."""

import json, os, socket, socketserver, subprocess, sys, time, zipfile
from pathlib import Path
from hashlib import sha256

here = Path(__file__).resolve().parent
address = str(here / "world.sock")
log = here / "actions.json"


def start(src):
    base = Path("/tmp/scienceworld-runtime")
    base.mkdir(mode=0o700)
    for package in ("science.zip", "bridge.zip", "runtime.zip"):
        with zipfile.ZipFile(src / package) as file:
            file.extractall(base)
    sys.path.insert(0, str(base))
    java = base / "jdk4py/java-runtime"
    for path in (java / "bin").iterdir():
        path.chmod(0o755)
    os.environ.update(
        JAVA_HOME=str(java),
        PATH=str(java / "bin") + ":" + os.environ["PATH"],
        JAVA_TOOL_OPTIONS="-Xmx1024m",
    )
    import py4j.java_gateway

    jar = next(base.rglob("py4j*.jar"))
    py4j.java_gateway.find_jar_path = lambda: str(jar)
    from scienceworld import ScienceWorldEnv

    return ScienceWorldEnv(envStepLimit=100)


def digest(obs):
    return sha256(obs.encode()).hexdigest()


def reset(env, name, variant):
    env.load(name, variant, generateGoldPath=False)
    obs, info = env.reset()
    desc = env.get_task_description()
    state = dict(
        initial=digest(desc + "\n" + obs),
        done=False,
        score=info["score"],
        steps=0,
        history=[],
    )
    return state, desc, obs


def step(env, state, actions):
    results = []
    for action in actions:
        if state["done"] or state["steps"] >= 100:
            break
        if not action.strip() or len(action) > 512 or not action.isprintable():
            results.append(dict(error="Use one short command per action."))
            continue
        obs, reward, done, info = env.step(action)
        state.update(done=done, score=info["score"], steps=state["steps"] + 1)
        results.append(
            dict(
                action=action,
                observation=obs,
                reward=reward,
                score=info["score"],
                done=done,
            )
        )
    state["history"].append(results)
    return dict(
        observations=results,
        score=state["score"],
        finished=state["done"] or state["steps"] >= 100,
        steps=state["steps"],
    )


def persist(state):
    scratch = log.with_suffix(".tmp")
    scratch.write_text(json.dumps(state))
    scratch.replace(log)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        actions = json.loads(self.rfile.readline())
        result = step(self.server.env, self.server.state, actions)
        persist(self.server.state)
        self.wfile.write(json.dumps(result).encode() + b"\n")


def main(action):
    if action == "serve":
        os.umask(0o077)
        case = json.loads((here / "case.json").read_bytes())
        env = start(here)
        state, _, _ = reset(env, case["name"], case["variant"])
        if state["initial"] != case["initial"] or state["score"] >= 100:
            raise ValueError("different initial state")
        persist(state)
        with socketserver.UnixStreamServer(address, Handler) as server:
            server.env, server.state = env, state
            server.serve_forever()
    elif action == "init":
        if log.exists() or Path(address).exists():
            raise ValueError("state left over")
        process = subprocess.Popen(
            [sys.executable, __file__, "serve"],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(600):
            if process.poll() is not None:
                break
            if Path(address).is_socket():
                return
            time.sleep(0.1)
        raise RuntimeError("simulator unavailable")
    elif action == "act":
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(90)
            client.connect(address)
            client.sendall(json.dumps(json.load(sys.stdin)["actions"]).encode() + b"\n")
            with client.makefile("rb") as response:
                print(json.dumps(json.loads(response.readline())))
    else:
        raise ValueError("only act is available")


if __name__ == "__main__":
    main(sys.argv[1])
