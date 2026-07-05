from flask import Flask, request, jsonify
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

import config
import db
import scoring


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or config.DB_PATH
    db.init_db(app.config["DB_PATH"])

    limiter = Limiter(get_remote_address, app=app, storage_uri="memory://")

    def get_conn():
        return db.get_connection(app.config["DB_PATH"])

    @app.post("/submissions")
    @limiter.limit(config.RATE_LIMIT_SUBMISSIONS)
    def create_submission():
        payload = request.get_json(silent=True) or {}
        content = payload.get("content", "")
        if not isinstance(content, str) or not content.strip():
            return jsonify({"error": "content is required and must be a non-empty string"}), 400

        result = scoring.score_submission(content)

        conn = get_conn()
        try:
            submission = db.create_submission(
                conn,
                content=content,
                verdict=result["verdict"],
                confidence=result["confidence"],
                label_text=result["label"],
                signals=result["signals"],
            )
        finally:
            conn.close()

        return jsonify(submission), 201

    @app.get("/submissions/<int:submission_id>")
    def get_submission(submission_id):
        conn = get_conn()
        try:
            submission = db.get_submission(conn, submission_id)
        finally:
            conn.close()

        if submission is None:
            return jsonify({"error": "submission not found"}), 404
        return jsonify(submission)

    @app.post("/submissions/<int:submission_id>/appeal")
    def create_appeal(submission_id):
        payload = request.get_json(silent=True) or {}
        reasoning = payload.get("reasoning", "")
        if not isinstance(reasoning, str) or not reasoning.strip():
            return jsonify({"error": "reasoning is required and must be a non-empty string"}), 400

        conn = get_conn()
        try:
            appeal = db.create_appeal(conn, submission_id, reasoning)
        finally:
            conn.close()

        if appeal is None:
            return jsonify({"error": "submission not found"}), 404
        return jsonify(appeal), 201

    @app.get("/log")
    def get_log():
        limit = request.args.get("limit", default=100, type=int)
        conn = get_conn()
        try:
            entries = db.get_audit_log(conn, limit=limit)
        finally:
            conn.close()
        return jsonify(entries)

    @app.get("/appeals")
    def get_appeals():
        conn = get_conn()
        try:
            queue = db.get_appeal_queue(conn)
        finally:
            conn.close()
        return jsonify(queue)

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True, port=5000)
