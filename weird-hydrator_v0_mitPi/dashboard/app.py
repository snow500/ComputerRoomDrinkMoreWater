"""Dashboard (Regelwerk-Anzeige) als lokale Flask-App."""
from flask import Flask, jsonify, render_template


def create_app(clock, engine, collectors, sched):
    app = Flask(__name__)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/status")
    def status():
        now = clock.now()
        collectors_status = {}
        for c in collectors:
            meta = c.meta()
            meta["value"] = c.last_value
            collectors_status[c.name] = meta
        return jsonify({
            "now": now.isoformat(timespec="seconds"),
            "engine": engine.status(now),
            "pump": engine.pump.status(),
            "leds": engine.leds.status(),
            "collectors": collectors_status,
        })

    @app.route("/api/insult")
    def insult():
        return jsonify({"text": engine.insult_text()})

    return app
