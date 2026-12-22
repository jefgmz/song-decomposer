"""Confinement of the process that opens files from anywhere (docs/adr/0005-security.md).

Audio decoders are C code reading whatever they are given. If one has a hole, the attacker is inside the
analysis process: so that process gives up, before opening the file, everything it does not need. It keeps
reading its own song, its program and the models, and writing its results. It loses the network, the rest
of the user's files, and the ability to start programs other than the m4a converter.

macOS: the system sandbox (Seatbelt), which `sandbox_init` applies to the calling process and its children.
Apple marks the call as deprecated but its own tools and browsers depend on it. Linux: Landlock for files,
a seccomp filter for the network. Both are one-way: nothing in the process can undo them.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import struct
import sys
from collections.abc import Iterable
from pathlib import Path

from decomposer.i18n import t


class CannotConfine(RuntimeError):
    pass


def enabled() -> bool:
    return os.environ.get("DECOMPOSER_SANDBOX", "1") != "0"


def program_paths() -> list[Path]:
    """Where the code itself lives: the interpreter, its packages and this one."""
    here = Path(__file__).resolve().parents[1]
    found = {Path(sys.prefix), Path(sys.base_prefix), here}
    found |= {Path(p) for p in sys.path if p and Path(p).is_dir() and "site-packages" in p}
    return sorted(found)


def converters() -> list[Path]:
    """The only programs an analysis may start: they decode m4a (decomposer.audio)."""
    tools = [shutil.which("ffmpeg"), "/usr/bin/afconvert"]
    out = {Path(t) for t in tools if t and Path(t).exists()}
    return sorted(out | {t.resolve() for t in out})


def confine(read: Iterable[Path], write: Iterable[Path]) -> None:
    """Give up everything but `read`, `write` and the program. Raises CannotConfine if the system cannot."""
    reads = [*program_paths(), *(Path(p) for p in read)]
    writes = [Path(p) for p in write]
    if sys.platform == "darwin":
        _seatbelt(seatbelt_profile(reads, writes))
    elif sys.platform == "linux":
        _linux(reads, writes)
    else:
        raise CannotConfine(t("no confinement on {p}", "sin aislamiento en {p}", p=sys.platform))


# -------------------------------------------------------------------------------------------- macOS


def _quoted(path: Path | str) -> str:
    text = str(path)
    if any(ord(c) < 32 for c in text):
        raise CannotConfine(t("path with control characters", "ruta con caracteres de control"))
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _subpaths(paths: Iterable[Path]) -> str:
    # Seatbelt judges the real path, and a rule on a symlink never matches.
    return " ".join(f"(subpath {_quoted(p.resolve())})" for p in paths)


# Services that would let the process act through another one: open apps, script them, read passwords.
_SERVICES = (
    "com.apple.SecurityServer",
    "com.apple.securityd.xpc",
    "com.apple.pasteboard.1",
    "com.apple.coreservices.appleevents",
    "com.apple.coreservices.launchservicesd",
    "com.apple.coreservices.quarantine-resolver",
    "com.apple.tccd",
    "com.apple.windowserver.active",
    "com.apple.screencapture.interactive",
)


def seatbelt_profile(read: Iterable[Path], write: Iterable[Path]) -> str:
    read, write = list(read), list(write)
    # Metal compiles its shaders into the per-user caches, in a folder named after the program.
    # By number (_CS_DARWIN_USER_TEMP_DIR and _CACHE_DIR): Python has no names for them.
    temp, caches = (Path(os.confstr(n) or "/private/var/folders").resolve() for n in (65537, 65538))
    metal = " ".join(
        f"(regex #{_quoted(f'^{root}/([^/]+/)?com[.]apple[.]([Mm]etal|gpuarchiver)')})"
        for root in (caches, temp)
    )
    services = " ".join(f"(global-name {_quoted(s)})" for s in _SERVICES)
    tools = " ".join(f"(literal {_quoted(t)})" for t in converters())
    # The last rule that matches wins.
    return f"""(version 1)
(allow default)
(deny network*)
(deny file-write*)
(deny file-read-data (subpath "/Users") (subpath "/Volumes") (subpath "/private/tmp") (subpath "/private/var/folders"))
(allow file-read-data {_subpaths([*read, *write])} {metal})
(allow file-write* {_subpaths(write)} {metal} (literal "/dev/null") (literal "/dev/dtracehelper"))
(deny process-exec*)
(allow process-exec* {tools})
(deny signal)
(allow signal (target self) (target children))
(deny mach-lookup {services})
(deny appleevent-send)
(deny lsopen)
(deny job-creation)
"""


def _seatbelt(profile: str) -> None:
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    init = getattr(lib, "sandbox_init", None)
    if init is None:
        raise CannotConfine(
            t("this macOS does not offer sandbox_init", "este macOS no ofrece sandbox_init")
        )
    init.argtypes = [ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p)]
    error = ctypes.c_char_p()
    if init(profile.encode(), 0, ctypes.byref(error)) != 0:
        raise CannotConfine((error.value or b"sandbox_init").decode(errors="replace"))


# -------------------------------------------------------------------------------------------- Linux

# (AUDIT_ARCH, socket, seccomp)
_ARCH = {"x86_64": (0xC000003E, 41, 317), "aarch64": (0xC00000B7, 198, 277)}
_LANDLOCK_CREATE, _LANDLOCK_ADD, _LANDLOCK_RESTRICT = 444, 445, 446
_IO_URING_SETUP = 425  # opens sockets without the `socket` call
_READ = 0b1100  # read file, read dir
_EXECUTE = 0b0001
_FILE_ONLY = 0b0111 | 1 << 14  # rights that make sense on a single file
# What libraries read at run time. /home, /root and other people's data are not here.
_SYSTEM = ("/usr", "/lib", "/lib64", "/bin", "/etc", "/proc", "/sys", "/dev")


def _linux(read: list[Path], write: list[Path]) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    if platform.machine() not in _ARCH or sys.byteorder != "little":
        raise CannotConfine(
            t("no confinement on {p}", "sin aislamiento en {p}", p=platform.machine())
        )
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS: required by both
        raise CannotConfine("prctl")
    _no_network(libc)
    _landlock(libc, read, write)


def network_filter(audit_arch: int, socket_nr: int) -> bytes:
    """A classic BPF program: only local (unix) sockets may be created."""
    load, jeq, jge, ret = 0x20, 0x15, 0x35, 0x06
    allow, refuse, kill = 0x7FFF0000, 0x00050000 | 13, 0x80000000  # errno 13: EACCES
    program = [
        (load, 0, 0, 4),  # architecture
        (jeq, 1, 0, audit_arch),
        (ret, 0, 0, kill),
        (load, 0, 0, 0),  # system call
        (jge, 4, 0, 0x40000000),  # x32 calls: the same ones under other numbers
        (jeq, 3, 0, _IO_URING_SETUP),
        (jeq, 0, 3, socket_nr),
        (load, 0, 0, 16),  # its first argument: the address family
        (jeq, 1, 0, 1),  # AF_UNIX
        (ret, 0, 0, refuse),
        (ret, 0, 0, allow),
    ]
    return b"".join(struct.pack("<HBBI", *i) for i in program)


def _no_network(libc: ctypes.CDLL) -> None:
    arch, socket_nr, seccomp_nr = _ARCH[platform.machine()]
    code = network_filter(arch, socket_nr)
    buf = ctypes.create_string_buffer(code, len(code))
    prog = struct.pack("<HxxxxxxQ", len(code) // 8, ctypes.addressof(buf))
    # SET_MODE_FILTER with TSYNC: also the threads numpy may have started already.
    if libc.syscall(ctypes.c_long(seccomp_nr), 1, 1, prog) != 0:
        raise CannotConfine(f"seccomp: {os.strerror(ctypes.get_errno())}")


def _landlock(libc: ctypes.CDLL, read: list[Path], write: list[Path]) -> None:
    def call(nr: int, *args: object) -> int:
        return libc.syscall(ctypes.c_long(nr), *args)

    version = call(_LANDLOCK_CREATE, None, ctypes.c_size_t(0), 1)
    if version < 1:
        raise CannotConfine(t("this kernel has no Landlock", "este kernel no tiene Landlock"))
    everything = (1 << {1: 13, 2: 14}.get(version, 15)) - 1
    attr = struct.pack("<Q", everything)
    rules = call(_LANDLOCK_CREATE, attr, ctypes.c_size_t(len(attr)), 0)
    if rules < 0:
        raise CannotConfine("landlock_create_ruleset")
    try:
        wanted = [(p, _READ | _EXECUTE) for p in (*map(Path, _SYSTEM), *read)]
        wanted += [
            (p, everything & ~_EXECUTE) for p in (*write, Path("/dev/shm"), Path("/dev/null"))
        ]
        for path, access in wanted:
            try:
                fd = os.open(path, os.O_PATH | os.O_CLOEXEC)  # type: ignore[attr-defined]
            except OSError:
                continue  # it does not exist here: nothing to allow
            try:
                rights = access if path.is_dir() else access & _FILE_ONLY & everything
                rule = struct.pack("<Qi", rights, fd)
                if call(_LANDLOCK_ADD, rules, 1, rule, 0) != 0:
                    raise CannotConfine(f"landlock_add_rule: {path}")
            finally:
                os.close(fd)
        if call(_LANDLOCK_RESTRICT, rules, 0) != 0:
            raise CannotConfine("landlock_restrict_self")
    finally:
        os.close(rules)
