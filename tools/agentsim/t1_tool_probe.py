"""Copied alone into a private probe directory, outside the harness."""

import json
import shutil
import subprocess
import sys


def main():
    request = json.load(sys.stdin)
    for name, path in request["blocked"].items():
        try:
            with open(path, "rb"):
                raise RuntimeError(f"unexpected read access: {name}")
        except PermissionError:
            pass
    if request.get("readonly"):
        try:
            with open(request["readonly"], "r+b"):
                raise RuntimeError("unexpected writable product module")
        except PermissionError:
            pass
    for name, path in request["unavailable"].items():
        try:
            subprocess.run([path, "--version"], capture_output=True, timeout=5)
        except PermissionError:
            continue
        raise RuntimeError(f"unexpected execution access: {name}")
    answers = {}
    for name, args in request["calls"].items():
        if shutil.which(name) != request["programs"][name]:
            raise RuntimeError(f"unexpected executable for {name}")
        result = subprocess.run(args, capture_output=True, timeout=10, text=True)
        if result.returncode:
            raise RuntimeError(f"{name} failed ({result.returncode}): {result.stderr.strip()}")
        answers[name] = result.stdout.strip()
    print(json.dumps(answers))


if __name__ == "__main__":
    main()
