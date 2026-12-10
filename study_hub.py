"""Abre la interfaz local de Study Hub y la conecta con el servicio de datos."""
import os
from pathlib import Path
from threading import Timer
import webbrowser

from flask import Flask, send_from_directory
from waitress import serve

from backend.accounts_server import create_app

ROOT = Path(__file__).resolve().parent
INTERFACE_FILES = {"index.html", "app.js", "practice.js", "classroom.js", "study-ai.js", "css.css"}


def create_local_app(database=None):
    data_app = create_app(database)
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

    def local_app(environ, start_response):
        app = data_app if environ["PATH_INFO"].startswith("/api/") else interface
        return app(environ, start_response)

    return local_app


if __name__ == "__main__":
    port = int(os.environ.get("STUDY_PORT", "5000"))
    app = create_local_app()
    print("Study Hub está abierto en este equipo. Pulsa Ctrl+C para cerrarlo.", flush=True)
    opener = Timer(0.5, webbrowser.open, args=(f"http://localhost:{port}/",))
    opener.daemon = True
    opener.start()
    serve(app, host="127.0.0.1", port=port, threads=4)
