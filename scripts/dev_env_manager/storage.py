"""Stream NTFS directory entries without opening every small file."""

import collections
import ctypes as ct
import hashlib
import html
import json
import os
import struct
import time

M = 1024**2


def entries(path):
    k = ct.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ct.c_void_p
    handle = ct.c_void_p(k.CreateFileW(path, 1, 7, None, 3, 0x02000000, None))
    if handle.value == ct.c_void_p(-1).value:
        raise ct.WinError(ct.get_last_error())
    buf = ct.create_string_buffer(65536)
    try:
        while k.GetFileInformationByHandleEx(handle, 10, buf, len(buf)):
            i = 0
            while True:
                step = struct.unpack_from("<I", buf, i)[0]
                ticks, length, alloc, attr, ns = struct.unpack_from("<QqqII", buf, i + 32)
                name = buf[i + 104 : i + 104 + ns].decode("utf-16le", "replace")
                if name not in (".", ".."):
                    yield name, attr, length, alloc, struct.unpack_from("<Q", buf, i + 96)[0], ticks
                if not step:
                    break
                i += step
        err = ct.get_last_error()
        if err != 18:
            raise ct.WinError(err)
    finally:
        k.CloseHandle(handle)


def digest(path, algo="sha256"):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, algo).hexdigest()


def scan(root, deep=False, minimum=M, cache=None, exclude=()):
    seen = set()
    errors = []
    dirs = {}
    groups = collections.defaultdict(list)
    cats = collections.Counter()
    big = []
    stats = collections.Counter()
    prefix = "\\\\?\\" + str(root)
    if str(root).startswith("\\\\"):
        prefix = "\\\\?\\UNC\\" + str(root)[2:]
    known = set(
        "node_modules .git .venv venv __pycache__ .gradle .next target dist build .cache .dart_tool .tools toolchain sdk android-sdk gradle-home gradle-user-home cache downloads".split()
    )

    def walk(path, r, cat=""):
        sub = []
        size = n = own = logical = 0
        try:
            for name, attr, length, alloc, fid, ticks in entries(path):
                if attr & 1024:
                    stats["skipped_links"] += 1
                    continue
                if attr & 16:
                    if name not in exclude:
                        sub.append(name)
                    continue
                logical += length
                n += 1
                if attr & 512:
                    stats["sparse"] += 1
                if fid in seen:
                    stats["shared_bytes"] += alloc
                    continue
                seen.add(fid)
                own += alloc
                cats[cat or "other"] += alloc
                if length >= 50 * M or (deep and length >= minimum):
                    rel = (r + "/" + name).lstrip("/")
                    if length >= 50 * M:
                        big.append((alloc, rel, length))
                    if deep and length >= minimum:
                        groups[length].append((rel, alloc, fid, ticks))
        except OSError as e:
            errors.append([r, str(e)])
        size = own
        for name in sorted(sub, key=str.casefold):
            a, b, l = walk(
                os.path.join(path, name),
                r + "/" + name if r else name,
                cat or (name if name in known else ""),
            )
            size += a
            n += b
            logical += l
        if r.count("/") <= 1 or size >= 10 * M:
            dirs[r] = dict(bytes=size, files=n, own=own, logical=logical)
        return size, n, logical

    walk(prefix, "")
    duplicates = []
    matched = 0
    for length, items in groups.items():
        if len(items) < 2:
            continue
        matches = {}
        for rel, alloc, fid, ticks in items:
            key = f"{fid}:{ticks}:{length}"
            val = cache.get(key) if cache is not None else None
            if val:
                stats["reused_hashes"] += 1
            else:
                try:
                    val = digest(os.path.join(prefix, rel.replace("/", "\\")))
                except OSError as e:
                    errors.append([rel, str(e)])
                    continue
                if cache is not None:
                    cache[key] = val
            if val in matches:
                matched += length
                duplicates.append([length, matches[val], rel, val])
            else:
                matches[val] = rel
    return dict(
        time=int(time.time()),
        total=dirs.pop(""),
        dirs=dirs,
        categories=dict(cats),
        stats=dict(stats),
        big=sorted(big, reverse=True),
        errors=errors,
        duplicates=sorted(duplicates, reverse=True),
        duplicate_logical=matched,
        deep=deep,
        min_bytes=minimum,
        cache_candidates=sum(cats[x] for x in (".cache", "cache", "downloads", "__pycache__")),
        confirmed_reclaimable=0,
    )


def fmt(n):
    return f"{n / 1024**3:,.2f} GiB" if n >= 1024**3 else f"{n / M:,.2f} MiB"


def render(data, mode):
    if mode == "json":
        return json.dumps(data, ensure_ascii=False, indent=2)
    d = data["dirs"]
    order = sorted(d, key=lambda x: -d[x]["bytes"])
    top = [p for p in order if "/" not in p]
    t = data["total"]
    h = html.escape
    title = f"Dev Env Manager · {fmt(t['bytes'])} · {t['files']:,} files"
    notes = [
        f"逻辑大小 Logical {fmt(t['logical'])}",
        f"重复内容 Duplicate {fmt(data['duplicate_logical'])}"
        if data["deep"]
        else "快速扫描 · hashes not checked",
        f"缓存候选 Cache candidates {fmt(data['cache_candidates'])}",
        "已确认可释放 Verified reclaimable 0 B · review with clean",
        f"异常 Errors {len(data['errors'])} · {data['stats']}",
        "硬链接仅计入首次遍历目录。Hard links counted once. Reparse points excluded.",
        "优先核对大目录及可重建缓存。Review dependencies before changing SDKs.",
    ]
    if mode == "md":
        return "\n".join(
            ["# " + title, *notes, "", "|Directory|Allocated|Files|", "|---|---:|---:|"]
            + [f"|{p}|{fmt(d[p]['bytes'])}|{d[p]['files']}|" for p in top]
        )
    s = """<!DOCTYPE html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Dev Env Manager</title><style>body{margin:4% auto;padding:0 4%;max-width:960px;background:#f1f5f7;color:#163349;font:16px/1.6 system-ui}
header,section,details{background:white;padding:12px 20px;margin:7px 0;border-radius:12px;overflow-wrap:anywhere}
header{background:#113449;color:white}summary{cursor:pointer}i{display:block;height:5px;background:#18ad94;margin-top:6px}
b{float:right}input{padding:10px;border:1px solid #bbb;width:80%}p{margin:6px 0}small{color:#567}</style>"""
    s += "<header><h1>" + title + "</h1>" + "<br>".join(map(h, notes)) + "</header>"
    s += (
        "<section>历史 History · "
        + " → ".join(fmt(x) for x in data.get("history", []) + [t["bytes"]])
        + "<br>"
        + h(str(data.get("warnings", [])))
        + "</section>"
    )
    s += '<h2>项目 Projects</h2><input placeholder="筛选 Filter" oninput="for(const e of document.querySelectorAll(\'.project\'))e.hidden=!e.textContent.toLowerCase().includes(this.value.toLowerCase())">'

    def line(label, size):
        return f"<p><b>{fmt(size)}</b>{h(label)}</p>"

    for p in top:
        s += f'<details class=project><summary><b>{fmt(d[p]["bytes"])}</b>{h(p)} · {d[p]["files"]:,}<i style="width:{100 * d[p]["bytes"] / max(1, d[top[0]]["bytes"])}%"></i></summary>'
        s += line("本层 Files", d[p]["own"])
        for q in order:
            if q.startswith(p + "/") and q.count("/") == 1:
                s += line(q, d[q]["bytes"])
        s += "<small>大文件 ≥ 50 MiB · included above</small>"
        for a, r, l in data["big"]:
            if r.startswith(p + "/"):
                s += line(r, a)
        s += "</details>"
    s += (
        "<h2>分类 Categories</h2><section>"
        + "".join(line(k, v) for k, v in sorted(data["categories"].items(), key=lambda x: -x[1]))
        + "</section>"
    )
    for key in ("duplicates", "errors", "tools"):
        items = data.get(key, [])
        s += (
            f"<details><summary>{key} ({len(items)})</summary>"
            + "".join("<p>" + h(str(row)) + "</p>" for row in items)
            + "</details>"
        )
    return s
