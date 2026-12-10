"""Per-frame analysis results and source catalogue files (schema v28).

Filled by hevelius-runner's ``volumes process`` step: it calibrates, plate solves
and extracts sources on the observatory PC, POSTs the frame summary here, then
PUTs the gzipped FITS source catalogue, which is stored under
``paths.catalog-path`` for the moving-object linker.
"""

import gzip
import json
import os

from flask import current_app, request, send_file
from flask.views import MethodView
from flask_jwt_extended import jwt_required
from flask_smorest import abort

from hevelius import config as hevelius_config, db
from hevelius.api.auth_utils import jwt_user_id_int
from hevelius.api.blueprint import blp
from hevelius.api.schemas import (
    FrameAnalysisResponseSchema,
    FrameAnalysisSchema,
    StatusMsgSchema,
)

# Writable columns, in insert order.
ANALYSIS_COLUMNS = (
    "status", "mid_time_jd", "time_err_s", "catalog_path", "extractor", "n_sources",
    "fwhm_arcsec", "astrom_rms", "zero_point", "lim_mag", "phot_band", "runner_version",
    "solver", "calibration", "ra_center", "dec_center", "pixscale", "rotation", "fov_x",
    "fov_y", "wcs", "bkg_median", "bkg_rms", "fwhm_px", "detect_threshold",
)
READ_COLUMNS = ANALYSIS_COLUMNS + ("catalog_server_path", "analysed_at")

MAX_CATALOG_BYTES = 200 * 1024 * 1024


def _task_row(cnx, task_id):
    """Return ``(user_id, scope_id)`` or abort 404."""
    rows = db.run_query(cnx, "SELECT user_id, scope_id FROM tasks WHERE task_id = %s", (task_id,))
    if not rows:
        cnx.close()
        abort(404, message=f"Task {task_id} not found")
    return rows[0]


def _check_owner(cnx, task_id):
    user_id, scope_id = _task_row(cnx, task_id)
    if user_id != jwt_user_id_int() and not current_app.testing:
        cnx.close()
        abort(403, message="You can only change analysis results of your own tasks")
    return scope_id


def _fetch(cnx, task_id):
    rows = db.run_query(
        cnx, f"SELECT {', '.join(READ_COLUMNS)} FROM frame_analysis WHERE task_id = %s", (task_id,)
    )
    return dict(zip(READ_COLUMNS, rows[0])) if rows else None


def _remove_file(path):
    if path and os.path.isfile(path):
        try:
            os.remove(path)
        except OSError as e:
            current_app.logger.warning("Could not remove catalogue %s: %s", path, e)


@blp.route("/tasks/<int:task_id>/analysis")
class FrameAnalysisResource(MethodView):
    @jwt_required()
    @blp.response(200, FrameAnalysisResponseSchema)
    def get(self, task_id):
        """Get the analysis summary of a frame (null if not analysed yet)."""
        cnx = db.connect()
        _task_row(cnx, task_id)
        analysis = _fetch(cnx, task_id)
        cnx.close()
        return {
            "status": True,
            "task_id": task_id,
            "analysis": analysis,
            "msg": "OK" if analysis else "Frame not analysed",
        }

    @jwt_required()
    @blp.arguments(FrameAnalysisSchema)
    @blp.response(200, FrameAnalysisResponseSchema)
    def post(self, data, task_id):
        """Store (replace) the analysis summary of a frame.

        Re-processing replaces the row; a catalogue uploaded earlier is kept until
        the runner uploads the new one.
        """
        cnx = db.connect()
        _check_owner(cnx, task_id)
        values = [data.get(c) for c in ANALYSIS_COLUMNS]
        wcs_idx = ANALYSIS_COLUMNS.index("wcs")
        if values[wcs_idx] is not None:
            values[wcs_idx] = json.dumps(values[wcs_idx])
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in ANALYSIS_COLUMNS)
        db.run_query(
            cnx,
            f"INSERT INTO frame_analysis (task_id, {', '.join(ANALYSIS_COLUMNS)}) "
            f"VALUES (%s, {', '.join(['%s'] * len(ANALYSIS_COLUMNS))}) "
            f"ON CONFLICT (task_id) DO UPDATE SET analysed_at = now(), {updates}",
            [task_id] + values,
        )
        analysis = _fetch(cnx, task_id)
        cnx.close()
        return {"status": True, "task_id": task_id, "analysis": analysis,
                "msg": f"Analysis for task {task_id} stored"}

    @jwt_required()
    @blp.response(200, StatusMsgSchema)
    def delete(self, task_id):
        """Remove the analysis summary and the stored catalogue of a frame."""
        cnx = db.connect()
        _check_owner(cnx, task_id)
        analysis = _fetch(cnx, task_id)
        db.run_query(cnx, "DELETE FROM frame_analysis WHERE task_id = %s", (task_id,))
        cnx.close()
        if analysis:
            _remove_file(analysis.get("catalog_server_path"))
        return {"status": True, "msg": f"Analysis for task {task_id} removed"}


@blp.route("/tasks/<int:task_id>/analysis/catalog")
class FrameCatalogResource(MethodView):
    @jwt_required()
    @blp.response(200, StatusMsgSchema)
    def put(self, task_id):
        """Upload the frame's source catalogue (gzipped FITS, request body).

        Needs the analysis summary to be POSTed first. Stored as
        ``<catalog-path>/<scope_id>/<task_id>.cat.fits.gz``.
        """
        if request.content_length and request.content_length > MAX_CATALOG_BYTES:
            abort(413, message=f"Catalogue larger than {MAX_CATALOG_BYTES} bytes")
        body = request.get_data(cache=False)
        if len(body) < 2 or body[:2] != b"\x1f\x8b":
            abort(400, message="Body must be a gzip-compressed FITS file")
        try:
            head = gzip.decompress(body)[:6]
        except (OSError, EOFError):
            abort(400, message="Body is not valid gzip data")
        if head != b"SIMPLE":
            abort(400, message="Compressed content is not a FITS file")

        cnx = db.connect()
        scope_id = _check_owner(cnx, task_id)
        if not db.run_query(cnx, "SELECT 1 FROM frame_analysis WHERE task_id = %s", (task_id,)):
            cnx.close()
            abort(409, message="POST the analysis summary before uploading its catalogue")

        directory = os.path.join(hevelius_config.catalog_path_get(), str(scope_id))
        path = os.path.join(directory, f"{task_id}.cat.fits.gz")
        os.makedirs(directory, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(body)
        os.replace(tmp, path)

        db.run_query(cnx, "UPDATE frame_analysis SET catalog_server_path = %s WHERE task_id = %s", (path, task_id))
        cnx.close()
        return {"status": True, "msg": f"Catalogue for task {task_id} stored ({len(body)} bytes)"}

    @jwt_required()
    def get(self, task_id):
        """Download the stored catalogue (gzipped FITS)."""
        cnx = db.connect()
        _task_row(cnx, task_id)
        analysis = _fetch(cnx, task_id)
        cnx.close()
        path = analysis.get("catalog_server_path") if analysis else None
        if not path or not os.path.isfile(path):
            abort(404, message="No catalogue stored for this task")
        return send_file(path, mimetype="application/gzip", as_attachment=True,
                         download_name=f"{task_id}.cat.fits.gz")
