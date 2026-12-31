"""Run a long media command (a render on another machine) as a detached job and wait for it in short slices.

Workflow steps are single agent turns, and Hermes moves any terminal call over 10 minutes to the background and
tells the agent to stop and wait for a notification - which would end the step while the render is still going.
This helper keeps the step in charge instead:

  python mediajob.py start --dir OUTPUT_FOLDER -- COMMAND [ARGS...]   starts COMMAND detached, prints its job id
  python mediajob.py wait  --dir OUTPUT_FOLDER [--job ID] [--max 540] waits up to --max seconds, printing new output;
                                                                     ends with JOB FINISHED (exit code) or
                                                                     JOB STILL RUNNING (run the same wait again)
  python mediajob.py list  --dir OUTPUT_FOLDER                         every job in the folder and its state

If the job's process on this PC dies while its render goes on elsewhere, `wait` runs the same command again to follow that
render - only for commands that printed "MEDIAJOB-CAN-RESUME <render job>"; they get that id in MEDIAJOB_RESUME and must
not start anything new.

Jobs live in OUTPUT_FOLDER/_jobs/<id>.*: .json (what to run; written once by `start`), .runner (the launched
process id; written by `start`), .pid (written by the job itself), .log (output), .exit (exit code, last). Each file has
one writer and is published atomically. The command keeps running if the agent's turn ends; waiting again later picks
it up. Only standard library; runs on Windows and POSIX.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

POLL_S = 5
RESUMES = 3                 # how often a job whose process died is picked up again
STARTUP_GRACE_S = 60        # a job whose process hasn't recorded itself yet counts as starting this long


def publish(path: Path, text: str) -> None:
    """Write a whole file atomically (readers never see a partial one)."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read_int(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def jobs_dir(folder: str) -> Path:
    d = Path(folder) / "_jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def pid_alive(pid: int) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259                                  # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


def state(d: Path, job: str) -> dict:
    info = json.loads((d / f"{job}.json").read_text(encoding="utf-8"))
    exit_file = d / f"{job}.exit"

    def finished() -> bool:
        if exit_file.exists():
            info["state"], info["exit"] = "finished", exit_file.read_text(encoding="utf-8").strip()
            return True
        return False
    if finished():
        return info
    pid, runner = read_int(d / f"{job}.pid"), read_int(d / f"{job}.runner")
    if pid_alive(pid) or pid_alive(runner):
        info["state"] = "running"
    elif not pid and time.time() - float(info.get("started", 0)) < STARTUP_GRACE_S:
        info["state"] = "running"             # still starting: the job hasn't recorded its process yet
    else:
        time.sleep(1)                         # a just-finished job may be writing its exit file
        if not finished():
            info["state"] = "lost"
    return info


def cmd_start(a) -> int:
    if not a.command:
        print("Give the command after --", file=sys.stderr)
        return 2
    d = jobs_dir(a.dir)
    job = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    publish(d / f"{job}.json", json.dumps({"id": job, "command": a.command, "cwd": os.getcwd(), "started": time.time()}))
    launch(a.dir, job)
    print(f"JOB STARTED {job}")
    print(f"Wait for it with: python \"{Path(__file__).resolve()}\" wait --dir \"{Path(a.dir).resolve()}\" --job {job}")
    return 0


def launch(folder: str, job: str, resume: str = "") -> None:
    """Start the detached process that runs the job's command (again, to follow render job `resume`)."""
    d = jobs_dir(folder)
    flags = 0
    if os.name == "nt":
        # Its own process group, no console, and out of the caller's job object, so it outlives the terminal call.
        flags = 0x00000008 | 0x00000200 | 0x01000000      # DETACHED_PROCESS | NEW_PROCESS_GROUP | BREAKAWAY_FROM_JOB
    args = [sys.executable, str(Path(__file__).resolve()), "_run", "--dir", str(Path(folder).resolve()), "--job", job]
    if resume:
        args += ["--resume", resume]
    try:
        p = subprocess.Popen(args, creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, start_new_session=os.name != "nt")
    except OSError:
        if os.name != "nt":
            raise
        p = subprocess.Popen(args, creationflags=flags & ~0x01000000, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    publish(d / f"{job}.runner", str(p.pid))


def pick_up(folder: str, job: str) -> str:
    """The job's process is gone: follow its render again if the command can. Returns the render job, or ""."""
    d = jobs_dir(folder)
    log = d / f"{job}.log"
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    can = re.findall(r"^MEDIAJOB-CAN-RESUME (\d{8}-\d{6}-[0-9a-f]+)\s*$", text, re.M)
    if len(set(can)) != 1 or (d / f"{job}.lost-checked").exists():
        return ""
    claims = list(d.glob(f"{job}.resume-*"))
    claim = d / f"{job}.resume-{read_int(d / f'{job}.runner')}"      # one per process that died, so one waiter acts
    try:
        if len(claims) >= RESUMES and claim not in claims:
            return ""
        with open(claim, "x") as f:
            f.write(str(time.time()))
    except FileExistsError:
        try:
            fresh = time.time() - claim.stat().st_mtime < STARTUP_GRACE_S
        except OSError:
            fresh = False
        return can[0] if fresh else ""                              # another waiter is starting it right now
    launch(folder, job, can[0])
    return can[0]


def cmd_run(a) -> int:
    """The detached middle process: runs the command, logs its output, records its exit code."""
    d = Path(a.dir) / "_jobs"
    info = json.loads((d / f"{a.job}.json").read_text(encoding="utf-8"))
    publish(d / f"{a.job}.pid", str(os.getpid()))
    code = 1
    with open(d / f"{a.job}.log", "ab", buffering=0) as log:
        try:
            env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
            env.pop("MEDIAJOB_RESUME", None)
            if a.resume:
                env["MEDIAJOB_RESUME"] = a.resume
            code = subprocess.call(info["command"], cwd=info.get("cwd") or None, stdout=log, stderr=log,
                                   stdin=subprocess.DEVNULL, env=env)
        except Exception as exc:                       # e.g. the program does not exist
            log.write(f"\n[mediajob] could not run the command: {exc}\n".encode())
    publish(d / f"{a.job}.exit", str(code))
    return 0


def latest_job(d: Path) -> str:
    jobs = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime)
    if not jobs:
        raise SystemExit("No jobs in this folder.")
    running = [p.stem for p in jobs if state(d, p.stem)["state"] == "running"]
    return running[-1] if running else jobs[-1].stem


def cmd_wait(a) -> int:
    d = jobs_dir(a.dir)
    job = a.job or latest_job(d)
    if not (d / f"{job}.json").exists():
        raise SystemExit(f"No job {job} in {d}.")
    log, offset_file = d / f"{job}.log", d / f"{job}.seen"
    offset = int(offset_file.read_text() or 0) if offset_file.exists() else 0
    end = time.time() + max(1, min(a.max, 570))
    while True:
        if log.exists() and log.stat().st_size > offset:
            with open(log, "rb") as f:
                f.seek(offset)
                chunk = f.read()
            offset += len(chunk)
            offset_file.write_text(str(offset))
            sys.stdout.write(chunk.decode("utf-8", "replace").replace("\r\n", "\n"))
            sys.stdout.flush()
        st = state(d, job)
        if st["state"] == "lost":
            mac = pick_up(a.dir, job)
            if mac:
                print(f"\n[mediajob] the process on this PC had stopped; following render job {mac} again", flush=True)
                time.sleep(1)
                if time.time() < end:
                    continue
                st["state"] = "running"
        if st["state"] != "running":
            break
        if time.time() >= end:
            print(f"\nJOB STILL RUNNING {job} ({int(time.time() - st['started'])} s so far). Run the same wait "
                  "command again; do not start the job a second time.")
            return 0
        time.sleep(max(0.2, min(POLL_S, end - time.time())))
    if log.exists() and log.stat().st_size > offset:              # output written just before it exited
        with open(log, "rb") as f:
            f.seek(offset)
            sys.stdout.write(f.read().decode("utf-8", "replace").replace("\r\n", "\n"))
        offset_file.write_text(str(log.stat().st_size))
    if st["state"] == "lost":
        # Leave a marker: the Workflows page refuses an ordinary Retry of this step until the owner has checked the Mac.
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        mac = re.findall(r"\bjob (\d{8}-\d{6}-[0-9a-f]+)\)", text)
        if not (d / f"{job}.lost-checked").exists():
            publish(d / f"{job}.lost", json.dumps({"job": job, "mac_job": mac[-1] if mac else None}))
        print(f"\nJOB LOST {job}: its process on this PC is gone without an exit code (the PC restarted or it was "
              "killed). The render on the Mac may still be running or finished. Do NOT start the render again - most "
              "render commands queue a brand-new job. Report STATUS: BLOCKED with the Mac job id from the output above "
              "(\"job <id>\") so the owner can check it.")
        return 3
    print(f"\nJOB FINISHED {job} exit={st['exit']}")
    return 0


def cmd_list(a) -> int:
    d = jobs_dir(a.dir)
    for p in sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime):
        st = state(d, p.stem)
        print(f"{p.stem}  {st['state']}{' exit=' + st['exit'] if st.get('exit') else ''}  {' '.join(st['command'])[:160]}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--dir", required=True)
    s.add_argument("command", nargs=argparse.REMAINDER)
    w = sub.add_parser("wait")
    w.add_argument("--dir", required=True)
    w.add_argument("--job")
    w.add_argument("--max", type=int, default=540)
    l = sub.add_parser("list")
    l.add_argument("--dir", required=True)
    r = sub.add_parser("_run")
    r.add_argument("--dir", required=True)
    r.add_argument("--job", required=True)
    r.add_argument("--resume", default="")
    a = ap.parse_args(argv)
    if a.cmd == "start":
        if a.command and a.command[0] == "--":
            a.command = a.command[1:]
        return cmd_start(a)
    return {"wait": cmd_wait, "list": cmd_list, "_run": cmd_run}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
