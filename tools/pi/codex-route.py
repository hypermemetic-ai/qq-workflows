"""Private request adapter to infer1's installed selector; never run its scheduling loop."""
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import socket
import stat
import sys
import time


def require(ok):
    if not ok:
        raise ValueError('Codex route unavailable')


def selected(router):
    settings = json.loads(Path(router['SETTINGS']).read_bytes())
    instance = settings['providerInstances'][router['INSTANCE']]
    require(instance['driver'] == 'codex' and instance.get('enabled', True))
    # current() understands shadow homes. Do not interpret a different home
    # override as the default login, or try to choose another account.
    config = instance['config']
    require(not config.get('homePath') and not any(
        var.get('name') == 'CODEX_HOME' for var in instance.get('environment', [])))
    name = router['current'](settings)
    home = router['ACCOUNTS'][name][0]
    try:
        require(name not in Path(router['EXCLUDE']).read_text().split())
    except FileNotFoundError:
        pass
    auth = Path(home) / 'auth.json'
    info = auth.lstat()
    require(auth.resolve() == auth and stat.S_ISREG(info.st_mode) and info.st_size > 0
            and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    return name, home


def access(router, home):
    token, account, expiry = router['tokens'](home)
    header, payload, signature = token.split('.')
    claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
    identity = claims['https://api.openai.com/auth']['chatgpt_account_id']
    # Reject invalid header bytes here, not in a downstream HTTP error that
    # could include the offending authorization header in the transcript.
    require(header and signature and isinstance(identity, str) and identity
            and all(32 < ord(c) < 127 for c in token + identity)
            and (not account or identity == account) and type(expiry) is int)
    return token, identity, expiry


def request(router, rejected, *, peek=False):
    require(not peek or rejected is None)
    name, home = selected(router)
    token, account, expiry = access(router, home)
    # A rejection can trigger the router's refresh, never a retry on a
    # different account or another refresh of an already replaced token.
    def fingerprint(value):
        return hashlib.sha256(value.encode()).hexdigest()

    binding = fingerprint(name + ':' + account)
    if rejected:
        require(rejected['binding'] == binding)

    def needs_refresh(current, expires):
        if rejected:
            return rejected['digest'] == fingerprint(current)
        return expires - time.time() < router['REFRESH_BEFORE']

    if needs_refresh(token, expiry):
        require(not peek)  # Optional preparation must never take the refresh lock.
        # Same lock, spacing, app-server and sole auth.json writer as the
        # selector. Don't queue a model request behind its idle-session wait.
        with (Path(router['STATE']) / 'lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass  # Re-read below; never use an expired or rejected token.
            else:
                require(selected(router) == (name, home))
                current, identity, expires = access(router, home)
                require(identity == account)
                if needs_refresh(current, expires):
                    router['refresh'](name, home)
            token, identity, expiry = access(router, home)
            require(identity == account)
    require(expiry > time.time() and selected(router) == (name, home))
    require(not rejected or rejected['digest'] != fingerprint(token))
    return dict(token=token, account=account, binding=binding)


def main():
    os.umask(0o077)
    router = runpy.run_path(str(Path.home() / '.local/bin/codex-route'))
    if sys.argv[1:] == ['check']:
        selected(router)  # Discovery is metadata-only, even near expiry.
        return
    require(sys.argv[1:] in (['request'], ['peek']))
    # Only the provider's private socket. Never stdout, arguments, a Pi
    # credential store, a tool result, or an environment variable.
    with socket.socket(fileno=3) as channel:
        require(channel.family == socket.AF_UNIX)
        channel.set_inheritable(False)
        previous = json.loads(sys.stdin.buffer.read(256))
        channel.sendall(json.dumps(request(router, previous, peek=sys.argv[1] == 'peek')).encode())


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit(1)  # Never include parser errors or credentials in logs.
