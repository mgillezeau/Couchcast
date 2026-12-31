"""Private, versioned Jackett for Windows. No service, UAC or global settings."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import socket
import subprocess
import tempfile
import zipfile
from pathlib import Path

import httpx

VERSION = "v0.25.388"
URL = f"https://github.com/Jackett/Jackett/releases/download/{VERSION}/Jackett.Binaries.Windows.zip"
SHA256 = "33e0d3a728734090dba012dd5d365054ae6549038ecbc1fb552326add54fb9b5"
log = logging.getLogger(__name__)


def install(root: Path) -> Path:
    target = root / VERSION
    exe = target / "Jackett" / "JackettConsole.exe"
    if exe.is_file():
        return exe
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        archive = Path(tmp) / "download.zip"
        digest = hashlib.sha256()
        with httpx.stream("GET", URL, follow_redirects=True, timeout=90) as response:
            response.raise_for_status()
            with archive.open("wb") as out:
                for chunk in response.iter_bytes():
                    digest.update(chunk)
                    out.write(chunk)
        if digest.hexdigest() != SHA256:
            raise ValueError("Invalid Jackett download checksum")
        staging = Path(tmp) / "unpacked"
        with zipfile.ZipFile(archive) as z:
            z.getinfo("Jackett/JackettConsole.exe")
            z.extractall(staging)
        staging.rename(target)
    return exe


def lifetime_job(pid):
    """Windows updates stop Python abruptly. Close only our child when Python exits."""
    import uuid
    import win32api
    import win32con
    import win32job

    job = win32job.CreateJobObject(None, str(uuid.uuid4()))
    kind = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, kind)
    limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, kind, limits)
    handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
    try:
        win32job.AssignProcessToJobObject(job, handle)
    finally:
        handle.Close()
    return job


class ManagedJackett:
    def __init__(self, data: Path, port: int):
        self.root = data / "jackett"
        self.profile = self.root / "profile"
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self.proc = None
        self.job = None
        self.status = "Preparing Jackett"

    def config(self):
        try:
            cfg = json.loads((self.profile / "ServerConfig.json").read_text("utf-8-sig"))
            if cfg.get("Port") == self.port and cfg.get("APIKey"):
                return cfg
        except (OSError, ValueError):
            pass
        return None

    async def start(self):
        if self.proc and self.proc.poll() is None:
            return
        self.status = "Preparing Jackett"
        exe = await asyncio.to_thread(install, self.root)
        self.profile.mkdir(exist_ok=True)
        path = self.profile / "ServerConfig.json"
        cfg = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", self.port))
        cfg.update(Port=self.port, AllowExternal=False, LocalBindAddress="127.0.0.1", UpdateDisabled=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg), encoding="utf-8")
        tmp.replace(path)
        self.status = "Starting Jackett"
        self.proc = subprocess.Popen(
            [exe, "--DataFolder", self.profile, "--NoUpdates", "--NoRestart"],
            cwd=self.profile, creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.job = lifetime_job(self.proc.pid)
        except Exception:
            self.stop()
            raise
        log.info("Started private Jackett PID %d on %s", self.proc.pid, self.url)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        self.job = None
