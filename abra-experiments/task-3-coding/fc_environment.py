"""Harbor 0.27.0 custom environment for prebuilt Shanghai FC templates."""

import asyncio
import io
import json
import re
import shlex
import urllib.request
from pathlib import Path
from uuid import uuid4

from e2b import AsyncSandbox
from e2b.exceptions import SandboxException, SandboxNotFoundException
from e2b.sandbox.commands.command_handle import CommandExitException
from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.environments.capabilities import (
    EnvironmentCapabilities,
    EnvironmentResourceCapabilities,
)
from harbor.environments.e2b import (
    LOGIN_PATH_DROPIN,
    LOGIN_PATH_DROPIN_PATH,
    parse_image_env_capture,
)
from harbor.environments.options import EnvironmentOptions
from harbor.environments.tar_transfer import (
    extract_dir,
    pack_dir_to_bytes,
    remote_pack_command,
    remote_unpack_command,
)
from harbor.models.task.config import NetworkMode
from pydantic import Field

from runtime import API, DATA, DOMAIN, HERE, read, secret, sha


class FCOptions(EnvironmentOptions):
    prebuilt_template_id: str = Field(pattern=r"^[a-z0-9]{20}$")
    verifier_go_cache: str | None = Field(
        default=None, pattern=r"^hard51-0[12]/case-[0-9]{3}@[a-f0-9]{64}$"
    )


class FCEnvironment(BaseEnvironment):
    options_model = FCOptions

    @staticmethod
    def type():
        return "shanghai-fc"

    @classmethod
    def resource_capabilities(cls):
        return EnvironmentResourceCapabilities(cpu_request=True, memory_request=True)

    @property
    def capabilities(self):
        return EnvironmentCapabilities(
            disable_internet=True, dynamic_network_policy=True
        )

    def _validate_definition(self):
        if not self.task_env_config.docker_image:
            raise ValueError("FC replay requires a published task image")

    def _record(self, status):
        path = self.trial_paths.trial_dir / "fc_receipt.json"
        entry = {
            "template_id": self.options.prebuilt_template_id,
            "sandbox_id": self.sandbox.sandbox_id,
            "status": status,
            "termination_confirmation": getattr(self, "termination_confirmation", None),
            "verifier_go_cache": getattr(self, "installed_verifier_cache", None),
            "overcommit_memory": getattr(self, "overcommit_memory", None),
        }
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(entry) + "\n")
        temp.replace(path)

    @staticmethod
    def _internet(policy):
        if policy.network_mode not in (NetworkMode.NO_NETWORK, NetworkMode.PUBLIC):
            raise ValueError("FC replay supports public and no-network phases")
        return policy.network_mode == NetworkMode.PUBLIC

    async def start(self, force_build=False):
        self.sandbox = await AsyncSandbox.create(
            self.options.prebuilt_template_id,
            metadata={"trial": self.session_id},
            timeout=7800,
            allow_internet_access=self._internet(self.network_policy),
            api_url=API,
            domain=DOMAIN,
            api_key=secret("direct-e2b.key"),
            validate_api_key=False,
        )
        try:
            self._record("running")
            files = self.sandbox.files
            image_env, user = await asyncio.gather(
                files.read("/var/lib/harbor/image-env", user="root"),
                files.read("/var/lib/harbor/image-user", user="root"),
            )
            self.image_env = parse_image_env_capture(image_env)
            self.image_user = user.strip()
            if not self.image_env.get("PATH") or not re.fullmatch(
                r"[A-Za-z0-9_.-]+", self.image_user
            ):
                raise ValueError("Invalid image capture")
            await files.write(LOGIN_PATH_DROPIN_PATH, LOGIN_PATH_DROPIN, user="root")
            self.workdir = (
                await files.read("/var/lib/harbor/image-workdir", user="root")
            ).strip()
            if self.workdir not in ("/app", "/testbed"):
                raise ValueError("Unsupported benchmark working directory")
            # Harbor treats memory overcommit as best effort on managed kernels.
            kernel = await self.exec(
                "if command -v sysctl >/dev/null && test -w /proc/sys/vm/overcommit_memory; then sysctl -qw vm.overcommit_memory=1 || true; fi; cat /proc/sys/vm/overcommit_memory",
                cwd="/",
                user="root",
            )
            if kernel.return_code or kernel.stdout.strip() not in ("0", "1", "2"):
                raise RuntimeError("Could not read the sandbox memory policy")
            self.overcommit_memory = kernel.stdout.strip()
            self._record("running")
            await self.ensure_dirs(self._mount_targets(writable_only=True))
            if self.options.verifier_go_cache:
                await self._prime_go_cache()
        except BaseException:
            await self.stop(True)
            raise

    @staticmethod
    def _go_blob(module, suffix):
        item = module["files"][suffix]
        digest = item["sha256"]
        if (
            not re.fullmatch(r"[a-f0-9]{64}", digest)
            or not 0 < item["bytes"] <= 32 * 1024 * 1024
        ):
            raise ValueError("Invalid frozen Go artifact")
        cache = DATA.parent / "verified-go-artifacts" / digest
        if cache.is_file():
            data = cache.read_bytes()
        else:
            url = f"https://proxy.golang.org/{module['escaped']}/@v/{module['version']}.{suffix}"
            with urllib.request.urlopen(url, timeout=45) as response:
                if not response.geturl().startswith("https://"):
                    raise ValueError("Insecure Go module redirect")
                data = response.read(item["bytes"] + 1)
        if len(data) != item["bytes"] or sha(data) != digest:
            raise ValueError("Verifier dependency content changed")
        return data

    async def _prime_go_cache(self):
        """Populate only this replay's public module cache, outside the checkout."""
        locator, digest = self.options.verifier_go_cache.split("@")
        batch, case = locator.split("/")
        manifest = HERE / "batches" / batch / "verifier-go-modules" / (case + ".json")
        if sha(manifest.read_bytes()) != digest:
            raise ValueError("Verifier dependency manifest changed")
        item = read(manifest)
        if item["template_id"] != self.options.prebuilt_template_id:
            raise ValueError("Verifier dependency template mismatch")
        root = "/tmp/harbor-go-" + uuid4().hex
        try:
            for mod in item["modules"]:
                directory = f"{root}/{mod['escaped']}/@v"
                if (
                    not re.fullmatch(r"[A-Za-z0-9!_.+/-]+", mod["escaped"])
                    or ".." in mod["escaped"].split("/")
                    or not re.fullmatch(r"v[0-9][A-Za-z0-9.+-]*", mod["version"])
                ):
                    raise ValueError("Invalid Go module path or version")
                await self._transfer_command("mkdir -p -- " + shlex.quote(directory))
                for suffix in ("info", "mod", "zip"):
                    data = await asyncio.to_thread(self._go_blob, mod, suffix)
                    dest = f"{directory}/{mod['version']}.{suffix}"
                    await self.sandbox.files.write(dest, data, user="root")
                result = await self.exec(
                    "go mod download -json "
                    + shlex.quote(mod["path"] + "@" + mod["version"]),
                    cwd="/tmp",
                    timeout_sec=120,
                    env={
                        "GOWORK": "off",
                        "GOPROXY": "file://" + root,
                        "GOSUMDB": "off",
                        "GOTOOLCHAIN": "local",
                    },
                )
                if result.return_code:
                    raise RuntimeError("Could not prime frozen Go module")
                report = json.loads(result.stdout)
                if (report.get("Sum"), report.get("GoModSum")) != (
                    mod["sum"],
                    mod["go_mod_sum"],
                ):
                    raise ValueError(
                        "Go checksum differs from the official checksum database"
                    )
            self.installed_verifier_cache = self.options.verifier_go_cache
            self._record("running")
        finally:
            await self._transfer_command("rm -rf -- " + shlex.quote(root))

    async def _apply_network_policy(self, network_policy):
        await self.sandbox.update_network(
            {"allow_internet_access": self._internet(network_policy)}
        )

    async def stop(self, delete=True):
        import asyncio

        sandbox = getattr(self, "sandbox", None)
        if sandbox is not None:
            last_exc = None
            for delay in (0, 2, 4, 8, 16):
                if delay:
                    await asyncio.sleep(delay)
                try:
                    acknowledged = await sandbox.kill()
                    self.termination_confirmation = (
                        "delete_ack" if acknowledged else "delete_404"
                    )
                    last_exc = None
                    break
                except SandboxException as exc:
                    last_exc = exc
                    # A failed DELETE acknowledgement can accompany completed termination.
                    try:
                        await sandbox.get_info()
                    except SandboxNotFoundException:
                        self.termination_confirmation = "get_404_after_delete_error"
                        last_exc = None
                        break
                    except SandboxException:
                        continue
            if last_exc is not None:
                raise last_exc
            self._record("killed")
            self.sandbox = None

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None):
        try:
            result = await self.sandbox.commands.run(
                command,
                cwd=cwd or self.workdir,
                user=self.image_user if user is None else str(user),
                envs={**self.image_env, **self._startup_env(), **(env or {})},
                # Harbor owns the verifier deadline. Match its built-in E2B backend
                # when the caller did not set a command-specific timeout.
                timeout=timeout_sec or 0,
            )
        except CommandExitException as exc:
            result = exc
        return ExecResult(
            stdout=result.stdout, stderr=result.stderr, return_code=result.exit_code
        )

    async def upload_file(self, source_path, target_path):
        await self.sandbox.files.write(
            target_path, Path(source_path).read_bytes(), user="root"
        )

    async def download_file(self, source_path, target_path):
        data = await self.sandbox.files.read(source_path, format="bytes", user="root")
        target = Path(target_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    async def _transfer_command(self, command):
        result = await self.exec(command, cwd="/", user="root")
        if result.return_code:
            raise RuntimeError("FC directory transfer failed")

    async def upload_dir(self, source_dir, target_dir):
        archive = f"/tmp/harbor-{uuid4().hex}.tgz"
        packed = pack_dir_to_bytes(source_dir, compress=True, include_root=False)
        try:
            await self.sandbox.files.write(archive, packed.getvalue(), user="root")
            await self._transfer_command(
                remote_unpack_command(archive, target_dir, no_same_owner=True)
            )
        finally:
            await self._transfer_command("rm -f -- " + shlex.quote(archive))

    async def download_dir(self, source_dir, target_dir):
        archive = f"/tmp/harbor-{uuid4().hex}.tgz"
        try:
            await self._transfer_command(remote_pack_command(source_dir, archive))
            data = await self.sandbox.files.read(archive, format="bytes", user="root")
            refused = extract_dir(io.BytesIO(data), target_dir)
            if refused:
                raise RuntimeError("Harbor refused an unsafe archive member")
        finally:
            await self._transfer_command("rm -f -- " + shlex.quote(archive))
