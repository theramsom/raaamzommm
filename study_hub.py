"""Sirve la interfaz de Study Hub y su API desde el mismo origen."""
import argparse
import os
from pathlib import Path
from threading import Timer
import webbrowser

from flask import Flask, send_from_directory
from waitress import serve

from backend.accounts_server import MAX_REQUEST_BYTES, create_app

ROOT = Path(__file__).resolve().parent
INTERFACE_FILES = {"index.html", "app.js", "practice.js", "classroom.js", "study-ai.js", "css.css"}


def create_local_app(database=None):
    return create_web_app(create_app(database))


def create_hosted_app():
    hostname = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
    if not hostname:
        raise RuntimeError("Configura RENDER_EXTERNAL_HOSTNAME para publicar Study Hub.")
    database = Path(os.environ.get("STUDY_ACCOUNTS_DB", ""))
    if not database.is_absolute() or not database.parent.is_dir():
        raise RuntimeError("Configura STUDY_ACCOUNTS_DB dentro del disco persistente montado.")
    domains = os.environ.get("STUDY_PUBLIC_HOSTS", "").split(",")
    hosts = [hostname, *(domain.strip() for domain in domains if domain.strip())]
    return create_web_app(create_app(database, public_hosts=hosts))


def create_web_app(data_app):
    interface = Flask(__name__, static_folder=None)
    interface.config["TRUSTED_HOSTS"] = data_app.config["TRUSTED_HOSTS"]

    @interface.get("/")
    def index():
        return send_from_directory(ROOT, "index.html")

    @interface.get("/<filename>")
    def frontend_file(filename):
        if filename in INTERFACE_FILES:
            return send_from_directory(ROOT, filename)
        return "", 404

    @interface.get("/assets/<path:filename>")
    def assets(filename):
        return send_from_directory(ROOT / "assets", filename)

    def web_app(environ, start_response):
        app = data_app if environ["PATH_INFO"].startswith("/api/") else interface
        return app(environ, start_response)

    return web_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true", help="Inicia el servicio web de Render.")
    if parser.parse_args().render:
        app = create_hosted_app()
        port = int(os.environ.get("PORT", "10000"))
        # Render terminates HTTPS at its proxy and forwards the client address.
        serve(app, host="0.0.0.0", port=port, threads=4,
              max_request_body_size=MAX_REQUEST_BYTES,
              trusted_proxy="*", trusted_proxy_count=1,
              trusted_proxy_headers={"x-forwarded-for"})
        return

    port = int(os.environ.get("STUDY_PORT", "5000"))
    app = create_local_app()
    print("Study Hub está abierto en este equipo. Pulsa Ctrl+C para cerrarlo.", flush=True)
    opener = Timer(0.5, webbrowser.open, args=(f"http://localhost:{port}/",))
    opener.daemon = True
    opener.start()
    serve(app, host="127.0.0.1", port=port, threads=4)


if __name__ == "__main__":
    main()
