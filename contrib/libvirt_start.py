#!/usr/bin/env python3
"""Start the vi-scripter agent inside a libvirt Windows guest, through the QEMU guest agent.

    vi-scripter config "start=python3 /path/to/contrib/libvirt_start.py DOMAIN WINDOWS_USER"

vi-scripter appends the guest folder as the last argument. The user must be logged in on the guest:
LabVIEW needs an interactive session.
"""
import base64
import json
import subprocess
import sys
import time


def guest_agent(domain, command):
    result = subprocess.run(
        ["virsh", "-c", "qemu:///system", "qemu-agent-command", domain, json.dumps(command)],
        capture_output=True, text=True, check=True)
    return json.loads(result.stdout)["return"]


def quote(text):
    return "'" + text.replace("'", "''") + "'"


def script(user, folder):
    agent = folder.rstrip("\\") + "\\agent.ps1"
    # conhost --headless: the agent runs in the user's session without a console window.
    args = f'--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{agent}"'
    return "; ".join([
        "$ErrorActionPreference = 'Stop'",
        "$ProgressPreference = 'SilentlyContinue'",
        f"$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument {quote(args)}",
        f"$who = New-ScheduledTaskPrincipal -UserId {quote(user)} -LogonType Interactive",
        "$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit ([TimeSpan]::Zero)",
        "Register-ScheduledTask -Force -TaskName 'vi-scripter-agent' -Action $action -Principal $who "
        "-Settings $set | Out-Null",
        "Start-ScheduledTask -TaskName 'vi-scripter-agent'",
    ])


def main(domain, user, folder):
    encoded = base64.b64encode(script(user, folder).encode("utf-16-le")).decode()
    pid = guest_agent(domain, {"execute": "guest-exec", "arguments": {
        "path": "powershell.exe", "arg": ["-NoProfile", "-EncodedCommand", encoded],
        "capture-output": True}})["pid"]
    for _ in range(60):
        status = guest_agent(domain, {"execute": "guest-exec-status", "arguments": {"pid": pid}})
        if status.get("exited"):
            error = base64.b64decode(status.get("err-data", "")).decode("utf-8", "replace")
            if status.get("exitcode"):
                sys.exit(f"could not start the agent: {error}")
            return
        time.sleep(0.5)
    sys.exit("timeout while starting the agent")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
