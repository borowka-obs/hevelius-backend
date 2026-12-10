"""Frame processing results and source detections (schema v28).

Filled by hevelius-runner's ``volumes process`` step: calibrate, plate solve,
extract sources, then POST them here. Consumers: known-asteroid matching,
moving-object linking, MPC reporting, variable-star photometry.
"""

import json

from flask import current_app
from flask.views import MethodView
from flask_jwt_extended import jwt_required
from flask_smorest import abort
from psycopg2.extras import execute_values

from hevelius import db
from hevelius.api.auth_utils import jwt_user_id_int
from hevelius.api.blueprint import blp
from hevelius.api.schemas import (
    DetectionsGetResponseSchema,
    DetectionsQuerySchema,
    DetectionsUploadResponseSchema,
    DetectionsUploadSchema,
    StatusMsgSchema,
)

FRAME_COLUMNS = (
    "runner_version", "calibration", "solver", "ra", "decl", "pixscale", "rotation",
    "fov_x", "fov_y", "wcs", "bkg_median", "bkg_rms", "fwhm_median", "n_sources",
    "detect_threshold", "zeropoint", "mag_limit",
)

DETECTION_COLUMNS = (
    "x", "y", "ra", "decl", "flux", "flux_err", "mag_inst", "mag_err",
    "fwhm", "a", "b", "theta", "peak", "snr", "flags",
)


def _check_task_owner(cnx, task_id):
    """Abort 404 if the task does not exist, 403 if it belongs to another user."""
    rows = db.run_query(cnx, "SELECT user_id FROM tasks WHERE task_id = %s", (task_id,))
    if not rows:
        cnx.close()
        abort(404, message=f"Task {task_id} not found")
    if rows[0][0] != jwt_user_id_int() and not current_app.testing:
        cnx.close()
        abort(403, message="You can only change detections of your own tasks")


def _count(cnx, task_id):
    return db.run_query(cnx, "SELECT COUNT(*) FROM detections WHERE task_id = %s", (task_id,))[0][0]


@blp.route("/tasks/<int:task_id>/detections")
class TaskDetectionsResource(MethodView):
    @jwt_required()
    @blp.arguments(DetectionsQuerySchema, location="query")
    @blp.response(200, DetectionsGetResponseSchema)
    def get(self, args, task_id):
        """Get processing results and detected sources for a frame."""
        cnx = db.connect()
        if not db.run_query(cnx, "SELECT 1 FROM tasks WHERE task_id = %s", (task_id,)):
            cnx.close()
            abort(404, message=f"Task {task_id} not found")

        cols = ("processed_at",) + FRAME_COLUMNS
        frow = db.run_query(
            cnx, f"SELECT {', '.join(cols)} FROM frame_processing WHERE task_id = %s", (task_id,)
        )
        frame = dict(zip(cols, frow[0])) if frow else None

        dcols = ("detection_id",) + DETECTION_COLUMNS
        rows = db.run_query(
            cnx,
            f"SELECT {', '.join(dcols)} FROM detections WHERE task_id = %s "
            "ORDER BY detection_id LIMIT %s OFFSET %s",
            (task_id, args["limit"], args["offset"]),
        ) or []
        total = _count(cnx, task_id)
        cnx.close()
        return {
            "status": True,
            "task_id": task_id,
            "frame": frame,
            "total": total,
            "detections": [dict(zip(dcols, r)) for r in rows],
            "msg": "OK" if frame else "Frame not processed",
        }

    @jwt_required()
    @blp.arguments(DetectionsUploadSchema)
    @blp.response(200, DetectionsUploadResponseSchema)
    def post(self, data, task_id):
        """Store processing results and detections for a frame.

        Without ``append`` this replaces any earlier results for the task, so
        re-processing a frame is idempotent. Large frames are uploaded in chunks:
        the first request without ``append``, the rest with ``append: true``.
        """
        cnx = db.connect()
        _check_task_owner(cnx, task_id)

        if data["append"] and not db.run_query(
            cnx, "SELECT 1 FROM frame_processing WHERE task_id = %s", (task_id,)
        ):
            cnx.close()
            abort(400, message="append=true needs an earlier upload without append")

        frame = data.get("frame")
        detections = data["detections"]
        cnx.autocommit = False  # replace frame + detections atomically
        cur = cnx.cursor()
        try:
            if not data["append"]:
                values = [frame.get(c) for c in FRAME_COLUMNS]
                values[FRAME_COLUMNS.index("wcs")] = (
                    json.dumps(frame["wcs"]) if frame.get("wcs") is not None else None
                )
                updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in FRAME_COLUMNS)
                cur.execute("DELETE FROM detections WHERE task_id = %s", (task_id,))
                cur.execute(
                    f"INSERT INTO frame_processing (task_id, {', '.join(FRAME_COLUMNS)}) "
                    f"VALUES (%s, {', '.join(['%s'] * len(FRAME_COLUMNS))}) "
                    f"ON CONFLICT (task_id) DO UPDATE SET processed_at = now(), {updates}",
                    [task_id] + values,
                )

            if detections:
                execute_values(
                    cur,
                    f"INSERT INTO detections (task_id, {', '.join(DETECTION_COLUMNS)}) VALUES %s",
                    [(task_id,) + tuple(d.get(c) for c in DETECTION_COLUMNS) for d in detections],
                    page_size=5000,
                )
            cnx.commit()
        except Exception:
            cnx.rollback()
            cnx.close()
            raise
        finally:
            cur.close()

        total = _count(cnx, task_id)
        cnx.close()
        return {
            "status": True,
            "task_id": task_id,
            "inserted": len(detections),
            "total": total,
            "msg": f"Stored {len(detections)} detections for task {task_id}",
        }

    @jwt_required()
    @blp.response(200, StatusMsgSchema)
    def delete(self, task_id):
        """Remove processing results and detections for a frame."""
        cnx = db.connect()
        _check_task_owner(cnx, task_id)
        db.run_query(cnx, "DELETE FROM detections WHERE task_id = %s", (task_id,))
        db.run_query(cnx, "DELETE FROM frame_processing WHERE task_id = %s", (task_id,))
        cnx.close()
        return {"status": True, "msg": f"Detections for task {task_id} removed"}
