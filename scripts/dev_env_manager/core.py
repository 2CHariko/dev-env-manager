import contextlib
import ctypes
import hashlib
import json
import os
import sqlite3
import time
import uuid
from pathlib import Path

from . import config
from .detect import link
from .storage import digest


def check(p):
    p = Path(os.path.abspath(p))
    for q in [p, *p.parents]:
        if q.exists() and link(q):
            raise ValueError("Reparse point blocked " + str(q))
    return p


def atomic(p, data):
    check(p)
    p.parent.mkdir(exist_ok=True, parents=True)
    tmp = p.with_name(".dem-" + uuid.uuid4().hex)
    tmp.write_bytes(data)
    os.replace(tmp, p)


def encoded(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, indent=2, default=str).encode()


def signature(x):
    return hashlib.sha256(encoded(x)).hexdigest()


def key(root):
    return signature(str(root).casefold())[:24]


def lock_target(dev):
    p = Path(os.path.abspath(dev))
    return p.parent if p.name.lower() == ".dev" else p


@contextlib.contextmanager
def writer_lock(root, timeout_ms=15000):
    """Serialize planning and writes across agent processes in this Windows session."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    create.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(create(None, 0, "Local\\DevEnvManager-" + key(root.resolve())))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        status = kernel.WaitForSingleObject(handle, timeout_ms)
        if status == 258:
            raise TimeoutError("Workspace busy. Retry after the other agent finishes.")
        if status not in (0, 128):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if status == 128:
                raise RuntimeError(
                    "Interrupted writer. Check history and pending recovery records before retrying."
                )
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


class Context:
    def __init__(self, a, resolved=None):
        self.args = a
        if resolved is None:
            allow_global = a.cmd != "init"
            resolved = config.resolve(
                a.workspace, a.project, getattr(a, "global_", False), allow_global
            )
        self.root, self.project, self.dev, self.scope = resolved
        self.dbfile = self.dev / "registry.db"
        self.cfg, self.orig = config.load(self.root, self.project, a.set, self.dev)
        if a.offline:
            self.cfg["network"]["offline"] = True
        self.paths = config.paths(self.root, self.project, self.cfg, self.dev)
        self.net = self.cfg["network"]
        self.home = config.HOME
        self.internal = self.home / "operations" / key(lock_target(self.dev))
        self.trusted = str(self.root) in config.state().get("trusted", [])
        self.id = uuid.uuid4().hex
        self.undo = []
        self.db = None

    def target(self, t, v):
        mode = self.cfg["workspace"]["mode"]
        if mode == "system":
            raise ValueError("Use register in system mode")
        flag = {"java": "jdk", "android": "android_sdk"}.get(t, t)
        iso = (
            mode == "isolated"
            or mode == "hybrid"
            and not self.cfg["sharing"].get(flag, self.cfg["policy"]["prefer_shared_sdk"])
        )
        base = self.project / ".dev-local/sdk" if iso else self.paths["sdk"]
        return base / t / ("cmdline-tools" if t == "android" else "") / v

    def query(self, sql, args=()):
        if self.db is not None:
            return self.db.execute(sql, args).fetchall()
        if not self.dbfile.is_file():
            return []
        with contextlib.closing(sqlite3.connect(self.dbfile.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("pragma trusted_schema=off")
            return db.execute(sql, args).fetchall()

    def rows(self):
        return [json.loads(r[0]) for r in self.query("select value from tools")]

    def refs(self):
        return [dict(project=p, path=q) for p, q in self.query("select project,path from refs")]

    def register(self, row):
        path = row["path"]
        old = self.query("select value from tools where path=?", (path,))
        if old:
            raise ValueError("Already registered " + path)
        self.undo.append(["unregister", path])
        self.db.execute("insert into tools values (?,?)", (path, json.dumps(row)))

    def write(self, p, b):
        check(p)
        bak = None
        if p.exists():
            bak = self.paths["backups"] / self.id / str(len(self.undo))
            atomic(bak, p.read_bytes())
        atomic(p, b)
        self.undo.append(["file", str(p), str(bak) if bak else None, digest(p)])
        self.journal("pending")

    def stash(self, p):
        p = check(p)
        dst = p.parent / ".dem-quarantine" / self.id / p.name
        check(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        p.rename(dst)
        self.undo.append(["move", str(dst), str(p)])
        self.journal("pending")

    def references(self, project, paths):
        self.db.execute("delete from refs where project=?", (project,))
        self.db.executemany("insert into refs values (?,?)", [(project, p) for p in paths])

    def journal(self, status):
        atomic(
            self.internal / (self.id + ".json"),
            encoded(
                dict(
                    id=self.id,
                    root=str(self.root),
                    dev=str(self.dev),
                    status=status,
                    undo=self.undo,
                )
            ),
        )

    def reverse(self, steps, sql=True):
        if sql:
            released = {x[1] for x in steps if x[0] == "refs"}
            for action, *args in steps:
                p = check(Path(args[0]))
                if action == "file" and (
                    not p.is_file()
                    or digest(p) != args[2]
                    or (args[1] and not check(Path(args[1])).is_file())
                ):
                    raise ValueError("Backup or file changed " + str(p))
                if action == "move" and (not p.exists() or check(Path(args[1])).exists()):
                    raise ValueError("Restore collision")
                if action == "unregister" and any(
                    r["project"] not in released and Path(r["path"]) == p for r in self.refs()
                ):
                    raise ValueError("In use")
                if action == "register" and self.query("select 1 from tools where path=?", (str(p),)):
                    raise ValueError("Already registered")
        for action, *args in reversed(steps):
            p = Path(args[0])
            if action == "file":
                _, bak, after = args
                if not p.is_file() or digest(check(p)) != after:
                    raise ValueError("File changed: " + str(p))
                if bak:
                    atomic(p, check(Path(bak)).read_bytes())
                else:
                    self.stash(p)
            elif action == "move":
                dest = check(Path(args[1]))
                if dest.exists():
                    raise ValueError("Restore collision")
                check(p).rename(dest)
            elif action == "created":
                if p.exists():
                    self.stash(p)
            elif sql and action == "unregister":
                if self.query("select * from refs where path=?", (str(p),)):
                    raise ValueError("In use")
                self.db.execute("delete from tools where path=?", (str(p),))
            elif sql and action == "register":
                self.db.execute("insert into tools values (?,?)", args)
            elif sql and action == "refs":
                self.references(*args)

    @contextlib.contextmanager
    def transaction(self, plan):
        if self.args.cmd not in ("init", "global") and not self.dbfile.exists():
            raise ValueError(
                "Run global init --apply first" if self.scope == "global" else "Run init --apply first"
            )
        check(self.dbfile)
        self.dev.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.dbfile, timeout=10)) as db:
            self.db = db
            db.execute("pragma trusted_schema=off")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS tools(path text primary key collate nocase,value text);
            CREATE TABLE IF NOT EXISTS refs(project text collate nocase,path text collate nocase);
            CREATE TABLE IF NOT EXISTS operations(id text primary key,ts integer,action text,status text,plan text);
            CREATE TABLE IF NOT EXISTS scans(ts integer,bytes integer);
            CREATE TABLE IF NOT EXISTS hashes(k text primary key,val text);
            """)
            db.execute("begin immediate")
            try:
                self.journal("pending")
                yield
                status = "done"
                self.journal(status)
                db.execute(
                    "insert into operations values (?,?,?,?,?)",
                    (self.id, int(time.time()), self.args.cmd, status, encoded(plan).decode()),
                )
                db.commit()
            except BaseException:
                db.rollback()
                try:
                    self.reverse(list(self.undo), False)
                finally:
                    self.journal("failed")
                    db.execute(
                        "insert or ignore into operations values (?,?,?,?,?)",
                        (self.id, int(time.time()), self.args.cmd, "failed", "{}"),
                    )
                    db.commit()
                raise
            finally:
                self.db = None
