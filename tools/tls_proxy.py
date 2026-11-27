"""Tiny threaded TLS terminator used in front of waitress.

The school server never exposes HTTPS directly from waitress; this proxy wraps
each accepted socket in TLS using the school's certificate and forwards the
plain HTTP stream to waitress on 127.0.0.1. Waitress is told the request scheme
is https, so Django builds correct secure cookies and absolute URLs.
"""
import socket
import ssl
import threading

BUFFER = 64 * 1024


def _pipe(source, destination):
    try:
        while True:
            data = source.recv(BUFFER)
            if not data:
                break
            destination.sendall(data)
    except OSError:
        pass
    finally:
        try:
            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _handle(client, context, target_host, target_port, client_address):
    try:
        tls = context.wrap_socket(client, server_side=True)
    except ssl.SSLError:
        client.close()
        return
    try:
        upstream = socket.create_connection((target_host, target_port), timeout=30)
    except OSError:
        tls.close()
        return
    upstream.settimeout(None)
    tls.settimeout(None)
    client_thread = threading.Thread(target=_pipe, args=(tls, upstream), daemon=True)
    client_thread.start()
    _pipe(upstream, tls)
    client_thread.join(timeout=5)
    for sock in (upstream, tls):
        try:
            sock.close()
        except OSError:
            pass


def serve_tls(certfile, keyfile, listen_host, listen_port, target_host, target_port, logger=None):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=certfile, keyfile=keyfile)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((listen_host, listen_port))
        server.listen(128)
        if logger:
            logger.info("HTTPS proxy listening on %s:%s -> %s:%s", listen_host, listen_port, target_host, target_port)
        while True:
            try:
                client, address = server.accept()
            except OSError:
                continue
            threading.Thread(
                target=_handle,
                args=(client, context, target_host, target_port, address),
                daemon=True,
            ).start()


def probe_https(port, path="/health/", timeout=3):
    """Return the health JSON, or None. Used by the desktop control panel."""
    import json
    import ssl
    import urllib.request

    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(
            f"https://127.0.0.1:{port}{path}", timeout=timeout, context=context
        ) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
