from core.files import encoded, sha


def checked(path, digest):
    data = path.read_bytes()
    if sha(data) != digest:
        raise ValueError("publisher hash mismatch")
    return data


def local(cid, prompt, reference, system=None, image=None):
    spec = dict(
        instance_id=cid,
        mode="solve",
        execution_env="local",
        artifact_mode="final_message",
        cwd="/workspace/work",
        tools=[],
        enable_subagent=False,
        prompt_sha256=sha(prompt),
    )
    files = {"instruction.md": prompt}
    if system is not None:
        files["system_prompt.md"] = system
        spec["system_prompt_sha256"] = sha(system)
    if image:
        mime, data = image
        name = "figure." + mime.split("/")[1]
        files[name] = data
        spec["images"] = [dict(filename=name, mime_type=mime, sha256=sha(data))]
    return files, spec, encoded(reference)
