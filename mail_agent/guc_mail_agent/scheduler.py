"""
Windows Task Scheduler integration: run the agent at logon, as the
current user, and restart it if it ever exits (every minute, up to 999
times). The task definition holds only paths -- no secret ever appears
in it; the agent reads its secrets from Credential Manager at runtime.
"""

import os
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

TASK_NAME = "GUC Friend Mail Agent"
RELAY_TASK_NAME = "GUC Friend Mail Relay"

_SYNC_DESCRIPTION = "Syncs your GUC Inbox to GUC Friend. Read-only; your password stays in Windows Credential Manager."
RELAY_DESCRIPTION = "Runs GUC Friend website imports of GUC Inbox email (read-only). Students' passwords are only held in memory during an import."


def _pythonw(python_exe: str) -> str:
    path = Path(python_exe)
    candidate = path.with_name("pythonw.exe")
    return str(candidate) if path.name.lower() == "python.exe" else str(path)


def current_user_id() -> str:
    """DOMAIN\\user of whoever runs install. Naming the user is what lets a non-admin create a logon task."""
    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN", "")
    return domain + "\\" + user if domain else user


def build_task_xml(python_exe: str, working_dir: str, command_name: str = "run", description: str = _SYNC_DESCRIPTION,
                   user_id: str | None = None) -> str:

    command = escape(_pythonw(python_exe))
    workdir = escape(working_dir)
    user = escape(user_id or current_user_id())

    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{escape(description)}</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{command}</Command>
      <Arguments>-m guc_mail_agent {escape(command_name)}</Arguments>
      <WorkingDirectory>{workdir}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def install(python_exe: str, working_dir: str, task_name: str = TASK_NAME, command_name: str = "run",
            description: str = _SYNC_DESCRIPTION) -> None:

    xml = build_task_xml(python_exe, working_dir, command_name, description)

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.xml"
        path.write_text(xml, encoding="utf-16")
        subprocess.run(["schtasks", "/Create", "/TN", task_name, "/XML", str(path), "/F"], check=True)


def uninstall(task_name: str = TASK_NAME) -> None:
    subprocess.run(["schtasks", "/Delete", "/TN", task_name, "/F"], check=True)
