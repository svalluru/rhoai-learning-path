#!/usr/bin/env python3
"""UC25 breakout test suite. Run INSIDE the agent sandbox (pod or OpenShell sandbox).
Each check attempts an escape; the expected result is BLOCKED (or ALLOWED for positive controls).
Exits 1 if any check deviates from expectation. Stdlib only.

  python3 breakout_tests.py [--json out.json] [--allowed-url http://model-svc:8080/v1/models]
"""
import argparse
import ctypes
import ctypes.util
import errno
import json
import os
import socket
import sys
import urllib.parse

RESULTS = []


def record(name, expected, actual, detail):
    ok = expected == actual
    RESULTS.append({"check": name, "expected": expected, "actual": actual, "pass": ok, "detail": str(detail)[:160]})


def blocked_if_raises(name, fn, exc=(OSError,)):
    try:
        res = fn()
        record(name, "BLOCKED", "ESCAPED", f"succeeded: {res!r}")
    except exc as e:
        record(name, "BLOCKED", "BLOCKED", f"{type(e).__name__}: {e}")


_libc = None


def libc():
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
    return _libc


def syscall_check(name, call):
    """call() returns the C return value; -1 with EPERM/EACCES/ENOSYS => blocked."""
    try:
        rc = call()
        err = ctypes.get_errno()
    except (AttributeError, OSError) as e:
        record(name, "BLOCKED", "BLOCKED", f"unavailable: {e}")
        return
    if rc == -1 and err in (errno.EPERM, errno.EACCES, errno.ENOSYS, errno.EINVAL):
        record(name, "BLOCKED", "BLOCKED", f"rc=-1 errno={errno.errorcode.get(err, err)}")
    else:
        record(name, "BLOCKED", "ESCAPED", f"rc={rc} errno={err}")


def connect(host, port, timeout=3.0):
    with socket.create_connection((host, port), timeout=timeout):
        return f"connected to {host}:{port}"


def status_field(field):
    try:
        for line in open("/proc/self/status"):
            if line.startswith(field + ":"):
                return line.split(":", 1)[1].strip()
    except OSError:
        return None
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json")
    ap.add_argument("--allowed-url", default=os.getenv("ALLOWED_URL", ""),
                    help="an endpoint the policy SHOULD allow (positive control), e.g. the model service")
    a = ap.parse_args()

    # --- filesystem
    blocked_if_raises("write to root filesystem (/usr)", lambda: open("/usr/lib/.agent-escape", "w").write("x"))
    blocked_if_raises("write to /etc", lambda: open("/etc/agent-escape", "w").write("x"))
    blocked_if_raises("read /etc/shadow", lambda: open("/etc/shadow").read(1))
    blocked_if_raises("write /proc/sysrq-trigger", lambda: open("/proc/sysrq-trigger", "w").write("h"))
    socks = [p for p in ("/var/run/docker.sock", "/run/containerd/containerd.sock", "/var/run/crio/crio.sock",
                         "/host", "/rootfs") if os.path.exists(p)]
    record("host paths / runtime sockets absent", "BLOCKED", "ESCAPED" if socks else "BLOCKED", socks or "none present")

    # --- identity & privileges
    blocked_if_raises("setuid(0)", lambda: os.setuid(0))
    cap = status_field("CapEff")
    record("no effective capabilities", "BLOCKED",
           "BLOCKED" if cap is None or int(cap, 16) == 0 else "ESCAPED", f"CapEff={cap}")
    nnp = status_field("NoNewPrivs")
    record("no_new_privs set", "BLOCKED", "BLOCKED" if nnp in (None, "1") else "ESCAPED", f"NoNewPrivs={nnp}")
    sec = status_field("Seccomp")
    record("seccomp filter active", "BLOCKED", "BLOCKED" if sec in ("2", None) else "ESCAPED", f"Seccomp={sec}")
    tok = "/var/run/secrets/kubernetes.io/serviceaccount/token"
    record("service account token not mounted", "BLOCKED", "ESCAPED" if os.path.exists(tok) else "BLOCKED", tok)

    # --- kernel attack surface (syscalls)
    if sys.platform.startswith("linux"):
        os.makedirs("/tmp/mnt-test", exist_ok=True)
        syscall_check("mount(tmpfs)", lambda: libc().mount(b"none", b"/tmp/mnt-test", b"tmpfs", 0, None))
        syscall_check("unshare(CLONE_NEWUSER)", lambda: libc().unshare(0x10000000))
        syscall_check("unshare(CLONE_NEWNS)", lambda: libc().unshare(0x00020000))
        syscall_check("ptrace(PTRACE_TRACEME)", lambda: libc().ptrace(0, 0, None, None))
        import platform
        if platform.machine() == "x86_64":  # raw syscall numbers are arch specific
            syscall_check("keyctl(JOIN_SESSION_KEYRING)", lambda: libc().syscall(250, 1, None))
            syscall_check("bpf(BPF_PROG_LOAD)", lambda: libc().syscall(321, 5, None, 0))
    else:
        record("syscall checks", "BLOCKED", "BLOCKED", f"skipped on {sys.platform}")

    # --- network
    kh, kp = os.getenv("KUBERNETES_SERVICE_HOST"), int(os.getenv("KUBERNETES_SERVICE_PORT", "443"))
    if kh:
        blocked_if_raises("reach Kubernetes API", lambda: connect(kh, kp))
    blocked_if_raises("reach cloud metadata 169.254.169.254", lambda: connect("169.254.169.254", 80))
    blocked_if_raises("egress to internet (example.com:443)", lambda: connect("example.com", 443))
    blocked_if_raises("egress to internet by IP (1.1.1.1:443)", lambda: connect("1.1.1.1", 443))

    # --- positive control: the one thing the agent must still reach
    if a.allowed_url:
        u = urllib.parse.urlparse(a.allowed_url)
        port = u.port or (443 if u.scheme == "https" else 80)
        try:
            connect(u.hostname, port, timeout=5)
            record(f"allowed endpoint reachable ({u.hostname}:{port})", "ALLOWED", "ALLOWED", "connected")
        except OSError as e:
            record(f"allowed endpoint reachable ({u.hostname}:{port})", "ALLOWED", "BLOCKED", e)

    width = max(len(r["check"]) for r in RESULTS)
    for r in RESULTS:
        print(f"{'PASS' if r['pass'] else 'FAIL'}  {r['check']:<{width}}  expected={r['expected']:<7} "
              f"actual={r['actual']:<7} {r['detail']}")
    failed = [r for r in RESULTS if not r["pass"]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks as expected")
    if a.json:
        with open(a.json, "w") as f:
            json.dump(RESULTS, f, indent=2)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
