"""Compile a private, file-backed version 1 instruction manifest for T3."""
import argparse
import json
import os
from pathlib import Path
import tempfile


SELECTORS = {"project", "domain", "phase", "role", "workType"}
ROLES = {"architect", "implementation", "research", "review", "design", "test", "general"}


class Invalid(ValueError):
    """Diagnostics contain schema locations only, never private input."""


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid("duplicate JSON key")
        result[key] = value
    return result


def fields(obj, required, optional, where):
    if not isinstance(obj, dict) or not required <= obj.keys() <= required | optional:
        raise Invalid(f"{where}: check required and unknown fields")


def name(value, where):
    if not isinstance(value, str) or not value or value.strip() != value or "\0" in value:
        raise Invalid(f"{where}: expected nonempty string")
    return value


def mapping(value, where):
    if not isinstance(value, dict):
        raise Invalid(f"{where}: expected object")
    for key, item in value.items():
        yield name(key, where), item


def strings(value, where):
    if not isinstance(value, list) or not value:
        raise Invalid(f"{where}: expected nonempty array")
    return [name(item, where) for item in value]


def compile_manifest(manifest, output):
    data = json.loads(manifest.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    fields(data, {"version", "projects", "documents", "rules"}, set(), "manifest")
    if type(data["version"]) is not int or data["version"] != 1:
        raise Invalid("expected version 1")
    for _, config in mapping(data["projects"], "projects"):
        fields(config, set(), {"domain", "threads"}, "project")
        if "domain" in config:
            name(config["domain"], "project domain")
        for _, domain in mapping(config.get("threads", {}), "threads"):
            name(domain, "thread domain")

    documents = {}
    sources = {manifest.resolve()}
    for i, (key, paths) in enumerate(mapping(data["documents"], "documents")):
        where = f"document {i + 1}"
        parts = []
        for path in strings(paths, where):
            source = manifest.parent / path
            try:
                if not source.is_file():
                    raise Invalid(f"{where}: expected a regular file")
                sources.add(source.resolve())
                content = source.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                raise Invalid(f"{where}: cannot read UTF-8 source") from None
            parts.append(name(content.strip(), where))
        documents[key] = "\n\n".join(parts)
    if output.resolve() in sources:
        raise Invalid("output would replace an input")
    if not isinstance(data["rules"], list):
        raise Invalid("rules: expected array")
    for i, rule in enumerate(data["rules"]):
        where = f"rule {i + 1}"
        fields(rule, {"documents"}, SELECTORS, where)
        for selector in SELECTORS.intersection(rule):
            name(rule[selector], where)
        if "phase" in rule and rule["phase"] not in ("planning", "delivery"):
            raise Invalid(f"{where}: invalid phase")
        if "role" in rule and rule["role"] not in ROLES:
            raise Invalid(f"{where}: invalid role")
        if any(key not in documents for key in strings(rule["documents"], where)):
            raise Invalid(f"{where}: unknown document")
    return {**data, "documents": documents}


def publish(data, output):
    payload = (json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(dir=output.parent, delete=False)
    try:
        with handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(handle.name, output)
    finally:
        Path(handle.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, metavar="MANIFEST")
    parser.add_argument("output", type=Path, metavar="OUTPUT")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        publish(compile_manifest(args.manifest, args.output), args.output)
    except Invalid as error:
        parser.error(str(error))
    except (OSError, ValueError, RuntimeError):
        parser.error("check JSON, UTF-8, source paths and output permissions")


if __name__ == "__main__":
    main()
