"""Generic chunked transport for oversized DinD attachments (>45 MiB) with in-guest SHA-256 verification."""

import posixpath
import shlex

from backends.abra import require
from core.files import sha

SPLIT_THRESHOLD = 45 * 1024 * 1024
CHUNK_SIZE = 24 * 1024 * 1024
MAX_VERIFY_PARTS = 6
MAX_MOUNT_PARTS = 5


def _reassembly_command(target_path, part_paths, expected_sha, *, mode=None):
    chmod_stmt = f"os.chmod(target,{int(mode, 8)!r});" if mode is not None else ""
    code = (
        "import hashlib,os,pathlib,sys;"
        f"parts=[pathlib.Path(p) for p in {list(part_paths)!r}];"
        "data=b''.join(p.read_bytes() for p in parts);"
        f"hashlib.sha256(data).hexdigest()=={expected_sha!r} or sys.exit(73);"
        f"target=pathlib.Path({target_path!r});"
        "target.write_bytes(data);"
        f"{chmod_stmt}"
        "[p.unlink() for p in parts]"
    )
    return "python3 -c " + shlex.quote(code)


def _split_bytes(raw, *, part_size, max_parts):
    step = max(part_size, (len(raw) + max_parts - 1) // max_parts)
    chunks = [raw[i : i + step] for i in range(0, len(raw), step)]
    require(1 < len(chunks) <= max_parts and b"".join(chunks) == raw)
    return chunks


def pack_verification_files(
    data, spec, *, threshold=SPLIT_THRESHOLD, part_size=CHUNK_SIZE
):
    """Split oversized verification/post_verify files (>threshold) and prepend SHA-256 reassembly."""
    files_spec = spec.get("files") or {}
    oversized = [
        name
        for name in sorted(data)
        if name in files_spec and len(data[name]) > threshold
    ]
    if not oversized:
        return data, spec
    new_data = dict(data)
    new_files = dict(files_spec)
    prefixes = []
    for name in oversized:
        raw = new_data.pop(name)
        entry = new_files.pop(name)
        expected = sha(raw)
        require(entry.get("sha256") == expected)
        target_path = entry["path"]
        parent = posixpath.dirname(target_path)
        require(parent and target_path.startswith("/"))
        chunks = _split_bytes(raw, part_size=part_size, max_parts=MAX_VERIFY_PARTS)
        part_paths = []
        for idx, chunk in enumerate(chunks):
            part_name = f"_chunk_{sha(name.encode())[:8]}_{idx}.bin"
            part_path = posixpath.join(parent, part_name)
            require(part_name not in new_data and part_name not in new_files)
            new_data[part_name] = chunk
            new_files[part_name] = dict(path=part_path, sha256=sha(chunk))
            part_paths.append(part_path)
        prefixes.append(_reassembly_command(target_path, part_paths, expected))
    command = " && ".join(prefixes) + " && " + spec["command"]
    return new_data, dict(spec, command=command, files=new_files)


def pack_guest_mounts(files, spec, *, threshold=SPLIT_THRESHOLD, part_size=CHUNK_SIZE):
    """Split oversized DinD guest.mounts files (>threshold) and prepend SHA-256 reassembly."""
    guest = spec.get("guest")
    if not guest or not guest.get("mounts"):
        return files, spec
    mounts = guest["mounts"]
    oversized = [
        name
        for name in sorted(mounts)
        if name in files and len(files[name]) > threshold
    ]
    if not oversized:
        return files, spec
    new_files = dict(files)
    new_mounts = dict(mounts)
    prefixes = []
    for name in oversized:
        raw = new_files.pop(name)
        mount = new_mounts.pop(name)
        expected = sha(raw)
        require(mount.get("sha256") == expected and mount.get("name"))
        mode = mount.get("mode")
        # Keep total files <= 10 (including task_spec.json) to satisfy validate_material.
        budget = min(MAX_MOUNT_PARTS, 9 - len(new_files))
        require(budget >= 2)
        chunks = _split_bytes(raw, part_size=part_size, max_parts=budget)
        part_paths = []
        for idx, chunk in enumerate(chunks):
            part_name = f"_chunk_{sha(name.encode())[:8]}_{idx}.bin"
            require(part_name not in new_files and part_name not in new_mounts)
            new_files[part_name] = chunk
            part_entry = dict(name=part_name, sha256=sha(chunk))
            if mode is not None:
                part_entry["mode"] = mode
            new_mounts[part_name] = part_entry
            part_paths.append("/tmp/abra-guest/" + part_name)
        target_path = "/tmp/abra-guest/" + mount["name"]
        prefixes.append(
            _reassembly_command(target_path, part_paths, expected, mode=mode)
        )
    prefix = " && ".join(prefixes)
    new_guest = dict(guest, mounts=new_mounts)
    new_spec = dict(spec, guest=new_guest)
    custom = guest.get("custom_tools")
    if custom and custom.get("init"):
        new_guest["custom_tools"] = dict(custom, init=prefix + " && " + custom["init"])
    elif spec.get("setup_command"):
        new_spec["setup_command"] = prefix + " && " + spec["setup_command"]
    else:
        new_spec["setup_command"] = prefix
    return new_files, new_spec
