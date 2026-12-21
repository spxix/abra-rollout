"""One AppWorld interpreter. Gold is absent until the platform ends the solve."""

import json, os, socket, socketserver, subprocess, sys, time, zipfile, hashlib
from pathlib import Path

home = Path(__file__).resolve().parent
address = str(home / "app.sock")
root = Path("/tmp/app-experiment")


def runtime(folder):
    root.mkdir(mode=0o700)
    os.chdir(root)
    with zipfile.ZipFile(folder / "engine.zip") as z:
        z.extractall(root)
    with zipfile.ZipFile(folder / "base.zip") as z:
        z.extractall(root)
    sys.path.insert(0, str(root))
    import appworld

    appworld.update_root(str(root))
    from appworld.common.crypto import unpack_bundle
    from appworld.common.constants import PASSWORD, SALT

    unpack_bundle(
        str(root / "appworld/.source/apps.bundle"),
        str(root / "appworld"),
        PASSWORD,
        SALT,
    )
    from appworld import AppWorld

    return AppWorld


def open_task(Engine, seed, experiment):
    with zipfile.ZipFile(seed) as z:
        z.extractall(root)
    (task,) = (root / "data/tasks").iterdir()
    if (task / "ground_truth").exists():
        raise ValueError("exposed evaluator")
    world = Engine(
        task_id=task.name, experiment_name=experiment, load_ground_truth=False
    )
    if world.task.ground_truth is not None:
        raise ValueError("unexpected ground truth")
    return world


def attach(world, gold):
    from appworld.ground_truth import GroundTruth

    with zipfile.ZipFile(gold) as z:
        z.extractall(root)
    world.task.ground_truth = GroundTruth.load(world.task_id, mode="full")


def assess(world):
    tracker = world.evaluate()
    return dict(
        passed=tracker.pass_count,
        tests=tracker.num_tests,
        success=bool(tracker.success),
    )


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        obj = json.loads(self.rfile.readline())
        world = self.server.world
        if isinstance(obj, str):
            obs = world.execute(obj)
            self.server.history.append(
                dict(command=digest(obj), observation=digest(obs))
            )
            value = dict(output=obs)
        elif obj == {"finish": True}:
            attach(world, Path("/tests/gold.zip"))
            value = assess(world)
            value.update(actions=self.server.history)
        else:
            raise ValueError("unrecognized operation")
        self.wfile.write(json.dumps(value).encode() + b"\n")


def request(command):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(180)
        s.connect(address)
        s.sendall(json.dumps(command).encode() + b"\n")
        return json.loads(s.makefile("rb").readline())


def main(action):
    if action == "serve":
        os.umask(0o077)
        engine = runtime(home)
        with (
            open_task(engine, home / "seed.zip", "solve") as world,
            socketserver.UnixStreamServer(address, Handler) as server,
        ):
            server.world = world
            server.history = []
            server.serve_forever()
    elif action == "init":
        if Path(address).exists() or root.exists():
            raise RuntimeError("dirty AppWorld guest")
        proc = subprocess.Popen(
            [sys.executable, __file__, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(1200):
            if proc.poll() is not None:
                break
            if Path(address).is_socket():
                return
            time.sleep(0.1)
        raise RuntimeError("AppWorld unavailable")
    elif action == "python":
        code = json.load(sys.stdin)["code"]
        if not isinstance(code, str):
            raise ValueError("invalid code")
        print(request(code)["output"])
    elif action == "finish":
        target = Path("/logs/verifier/reward.json")
        target.write_text(json.dumps(request({"finish": True})))
    else:
        raise ValueError("unknown operation")


if __name__ == "__main__":
    main(sys.argv[1])
