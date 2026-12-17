"""Print shell ``unset`` lines for the variables only privileged one-shot jobs need (DB-5).

    eval "$(python -m app.ops.runtime_env)"   # in the entrypoint, after the preflight, before exec

The serving process then starts without the migration role and the maintenance role. This does not
remove them from the container configuration (``docker inspect``); that needs a separate one-shot
migration/operator container.
"""

from app.core.hardening import PRIVILEGED_ENV

if __name__ == "__main__":
    for name in PRIVILEGED_ENV:
        print(f"unset {name}")
