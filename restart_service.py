#!/usr/bin/env python3
"""
restart_service.py
------------------
Called by Node.js (node 04-05-06-branchRestartVerify.js) via execFile.
Restarts a systemd service with retries, then verifies it came back up.

Usage:
    python3 restart_service.py <service_name> [max_attempts] [verify_wait_sec]

Arguments:
    service_name     Name of the systemd service (must be in ALLOWED_SERVICES)
    max_attempts     How many times to attempt restart (default: 3)
    verify_wait_sec  Seconds to wait before checking status (default: 5)

Exit codes:
    0  restart succeeded AND service verified running
    1  restart failed OR service did not come back up
    3  invalid/disallowed service name

Output: single-line JSON to stdout with keys:
    service      — service name
    restart      — { success, attempts, error }
    verification — { verified, active_state, pid }
    final_status — RESOLVED | RESTART_FAILED | RESTART_UNVERIFIED
"""

import sys
import subprocess
import json
import re
import time
import os

_env_services = os.environ.get("ALLOWED_SERVICES", "backup,postgresql,redis,nginx,mysql")
ALLOWED = {s.strip().lower() for s in _env_services.split(",") if s.strip()}


def sanitise(name: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_\-.]+", name):
        raise ValueError(f"Invalid service name format: {name!r}")
    if name.lower() not in ALLOWED:
        raise ValueError(f"Service '{name}' not in ALLOWED_SERVICES")
    return name.lower()


def restart(service: str, max_attempts: int) -> dict:
    last_error = None
    for attempt in range(1, max_attempts + 1):
        try:
            result = subprocess.run(
                ["sudo", "systemctl", "restart", service],
                capture_output=True,
                text=True,
                timeout=30
            )
            if result.returncode == 0:
                return {"success": True, "attempts": attempt, "error": None}
            last_error = result.stderr.strip() or f"Exit code {result.returncode}"
        except subprocess.TimeoutExpired:
            last_error = f"Restart timed out on attempt {attempt}"
        except Exception as e:
            last_error = str(e)

        if attempt < max_attempts:
            time.sleep(2)   # brief pause between retries

    return {"success": False, "attempts": max_attempts, "error": last_error}


def verify(service: str, wait_sec: float) -> dict:
    time.sleep(wait_sec)
    try:
        result = subprocess.run(
            ["systemctl", "status", service, "--no-pager"],
            capture_output=True,
            text=True,
            timeout=10
        )
    except subprocess.TimeoutExpired:
        return {"verified": False, "active_state": "timeout", "pid": None}

    output  = result.stdout + result.stderr
    running = (result.returncode == 0) and ("active (running)" in output)
    pid_m   = re.search(r"Main PID:\s+(\d+)", output)
    state_m = re.search(r"Active:\s+(.+?)(?:\s+since|\n|$)", output)

    return {
        "verified":     running,
        "active_state": state_m.group(1).strip() if state_m else "unknown",
        "pid":          int(pid_m.group(1)) if pid_m else None
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(json.dumps({"error": "Usage: restart_service.py <service> [max_attempts] [verify_wait_sec]"}))
        sys.exit(3)

    try:
        safe         = sanitise(sys.argv[1])
        max_attempts = int(sys.argv[2])   if len(sys.argv) > 2 else 3
        verify_wait  = float(sys.argv[3]) if len(sys.argv) > 3 else 5.0

        restart_result = restart(safe, max_attempts)
        verify_result  = (
            verify(safe, verify_wait)
            if restart_result["success"]
            else {"verified": False, "active_state": "not attempted", "pid": None}
        )

        if verify_result["verified"]:
            final_status = "RESOLVED"
        elif not restart_result["success"]:
            final_status = "RESTART_FAILED"
        else:
            final_status = "RESTART_UNVERIFIED"

        output = {
            "service":      safe,
            "restart":      restart_result,
            "verification": verify_result,
            "final_status": final_status
        }
        print(json.dumps(output))
        sys.exit(0 if verify_result["verified"] else 1)

    except ValueError as e:
        print(json.dumps({"error": str(e)}))
        sys.exit(3)

    except Exception as e:
        print(json.dumps({"error": f"Unexpected: {e}"}))
        sys.exit(1)
