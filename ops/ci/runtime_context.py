"""검증된 commit의 최소 build 입력만 다음 job으로 전달한다. 모델은 실행하지 않는다."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

FIXED_INPUTS = {"Dockerfile", ".dockerignore", "README.md", "pyproject.toml", "scripts/download_paddle_models.py"}
REQUIRED_INPUTS = FIXED_INPUTS | {"src/mate_ai/__init__.py", "src/mate_ai/app.py"}


def identity(environment: dict[str, str]) -> dict[str, str]:
    patterns = {"SOURCE_SHA": r"[0-9a-f]{40}", "SOURCE_RUN_ID": r"[1-9][0-9]*", "SOURCE_ATTEMPT": r"[1-9][0-9]*"}
    result = {key: environment.get(key, "") for key in patterns}
    if any(re.fullmatch(pattern, result[key]) is None for key, pattern in patterns.items()):
        raise ValueError("Missing or invalid source identity")
    return result


def git(repo: Path, *arguments: str) -> bytes:
    executable = shutil.which("git")
    if executable is None:
        raise ValueError("Git is required for provenance validation")
    return subprocess.run(  # noqa: S603 -- 고정 git 작업만 수행하며 shell을 사용하지 않는다.
        [executable, "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout


def allowed_input(name: str) -> bool:
    return name in FIXED_INPUTS or re.fullmatch(r"src/(?:[a-zA-Z0-9_]+/)*[a-zA-Z0-9_]+\.py", name) is not None


def regular_file(root: Path, relative: str) -> Path:
    path = root
    for part in Path(relative).parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("Symbolic links are not build inputs")
    if not path.is_file():
        raise ValueError("Missing regular build input")
    return path


def committed_inputs(repo: Path, source_sha: str) -> dict[str, bytes]:
    if git(repo, "rev-parse", "HEAD").decode().strip() != source_sha:
        raise ValueError("Checkout does not match verified commit")
    # 테스트가 tracked source를 바꿨다면 검증 전 소스를 게시하지 않는다.
    git(repo, "diff", "--exit-code", "HEAD", "--")
    result = {}
    for entry in git(repo, "ls-tree", "-rz", "--full-tree", source_sha).split(b"\0"):
        if not entry:
            continue
        metadata, raw_name = entry.split(b"\t", 1)
        name = raw_name.decode("utf-8")
        if not allowed_input(name):
            continue
        mode, kind, object_id = metadata.decode().split()
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise ValueError("Only committed regular files are build inputs")
        data = git(repo, "cat-file", "blob", object_id)
        if regular_file(repo, name).read_bytes() != data:
            raise ValueError("Build input changed after verification")
        result[name] = data
    if not REQUIRED_INPUTS <= result.keys():
        raise ValueError("Required build inputs are missing")
    return result


def manifest(inputs: dict[str, bytes], source: dict[str, str]) -> dict:
    return {"source": source, "files": {name: hashlib.sha256(data).hexdigest() for name, data in inputs.items()}}


def prepare(repo: Path, bundle: Path, source: dict[str, str]) -> None:
    inputs = committed_inputs(repo, source["SOURCE_SHA"])
    bundle.mkdir()  # 재사용 디렉터리의 파일이 섞이지 않도록 기존 경로면 실패한다.
    for name, data in inputs.items():
        target = bundle / "context" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (bundle / "provenance.json").write_text(json.dumps(manifest(inputs, source), sort_keys=True) + "\n")


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate provenance key")
        result[key] = value
    return result


def validate(repo: Path, bundle: Path, source: dict[str, str]) -> None:
    inputs = committed_inputs(repo, source["SOURCE_SHA"])
    if bundle.is_symlink() or not bundle.is_dir():
        raise ValueError("Invalid build bundle")
    actual_files = set()
    for path in bundle.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Build bundle contains non-regular inputs")
        if path.is_file():
            actual_files.add(path.relative_to(bundle).as_posix())
    if actual_files != {"provenance.json"} | {f"context/{name}" for name in inputs}:
        raise ValueError("Unexpected or missing build inputs")
    saved = json.loads((bundle / "provenance.json").read_text(), object_pairs_hook=unique_keys)
    if saved != manifest(inputs, source):
        raise ValueError("Build provenance does not match this verification")
    for name, data in inputs.items():
        if regular_file(bundle / "context", name).read_bytes() != data:
            raise ValueError("Transferred build input differs from verified commit")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["prepare", "validate"])
    parser.add_argument("bundle", type=Path)
    arguments = parser.parse_args()
    try:
        source = identity(dict(os.environ))
        {"prepare": prepare, "validate": validate}[arguments.operation](Path.cwd(), arguments.bundle, source)
    except (OSError, ValueError, subprocess.SubprocessError):
        # 파일 내용·git diff·환경변수는 오류 로그에 노출하지 않는다.
        raise SystemExit("Runtime context verification failed; publishing is blocked.") from None
    print("Runtime context verified.")


if __name__ == "__main__":
    main()
