"""Validate the shipped JSON Schemas, example pairs or a module's actual output."""
import argparse
import hashlib
import json
import ntpath
from functools import cache
from pathlib import Path, PureWindowsPath

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent


def decode(raw: bytes):
    def unique(pairs):
        result = {}
        for name, value in pairs:
            if name in result:
                raise ValueError(f"Duplicate JSON property: {name}")
            result[name] = value
        return result

    def invalid(token):
        raise ValueError(f"Invalid JSON constant: {token}")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)


@cache
def schema(name):
    document = decode((HERE / f"{name}.schema.json").read_bytes())
    Draft202012Validator.check_schema(document)
    return Draft202012Validator(document)


def validate(name, value):
    error = next(schema(name).iter_errors(value), None)
    if error is not None:
        raise ValueError(f"{name} schema {error.json_path}: {error.validator}")


def safe_path(root, relative, *, evidence=False):
    parts = relative.split("/")
    def reserved(part):
        if hasattr(ntpath, "isreserved"):
            return ntpath.isreserved(part)
        return PureWindowsPath(part).is_reserved()  # Python 3.12

    if (not parts or any(part in ("", ".", "..") or part.endswith((" ", "."))
            or reserved(part) for part in parts)
            or any(c in relative for c in '\\:<>"|?*')
            or any(ord(c) < 32 for c in relative)
            or (evidence and parts[0] != "evidence")):
        raise ValueError(f"Unsafe path: {relative!r}")
    base = Path(root).resolve()
    path = base
    for part in parts:
        path = path / part
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError(f"Linked path: {relative!r}")
    if not path.resolve().is_relative_to(base):
        raise ValueError(f"Escaping path: {relative!r}")
    if evidence and path.exists() and path.stat().st_nlink > 1:
        raise ValueError(f"Hard-linked evidence: {relative!r}")
    return path


def verified_file(root, ref, *, evidence=False):
    path = safe_path(root, ref["path"], evidence=evidence)
    if not path.is_file() or path.stat().st_size != ref["size"]:
        raise ValueError(f"Missing file or size mismatch: {ref['path']}")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != ref["sha256"]:
        raise ValueError(f"SHA-256 mismatch: {ref['path']}")
    return path


def read_request(raw):
    value = decode(raw)
    validate("request", value)
    ids = [case["id"] for case in value["cases"]]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate case ID in plan")
    return value


def check_request(raw, root):
    value = read_request(raw)
    for ref in [*value["targets"].values(), *(case["input"] for case in value["cases"])]:
        verified_file(root, ref)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--result", type=Path)
    parser.add_argument("--examples", action="store_true")
    args = parser.parse_args()
    from backend.evaluation import accept_result

    if args.examples and (args.request or args.result):
        parser.error("Pass --examples or a specific request/result pair")
    if not args.examples and not args.request:
        parser.error("--request or --examples is required")
    pairs = [(args.request, args.result)]
    if args.examples:
        pairs = [(p, p.with_name("result.json")) for p in sorted((HERE / "examples").glob("*/request.json"))]
        if len(pairs) != 2:
            parser.exit(1, "Expected static and dynamic examples\n")
    for request, result in pairs:
        try:
            raw = request.read_bytes()
            check_request(raw, request.parent)
            if result:
                evaluation = accept_result(raw, result.read_bytes(), request.parent)
                if evaluation["status"] != "accepted":
                    raise ValueError(f"{evaluation['status']}: {evaluation['reasons']}")
            print(f"OK {request}")
        except (OSError, ValueError) as exc:
            parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
