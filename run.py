"""Application entrypoint for local development and WSGI servers."""

from app import create_app

app = create_app()

if __name__ == "__main__":
    cfg = app.config["APP_CONFIG"]
    app.run(host="0.0.0.0", port=cfg.port, debug=(cfg.flask_env != "production"))
