import json
import os
import unittest

from flask_jwt_extended import create_access_token

from hevelius.api import app
from tests.dbtest import use_repository

TASK_ID = 12600  # user 1, from tests/test-data.psql


def _frame(**kw):
    frame = {
        "runner_version": "0.test",
        "calibration": "dark,flat",
        "solver": "astap",
        "ra": 10.5,
        "decl": -20.25,
        "pixscale": 1.55,
        "rotation": 12.0,
        "fov_x": 4.12,
        "fov_y": 2.75,
        "wcs": {"CTYPE1": "RA---TAN", "CRVAL1": 10.5},
        "bkg_median": 812.0,
        "bkg_rms": 11.5,
        "fwhm_median": 2.4,
        "n_sources": 3,
        "detect_threshold": 5.0,
    }
    frame.update(kw)
    return frame


def _det(i):
    return {"x": 10.0 + i, "y": 20.0 + i, "ra": 10.5 + i * 1e-3, "decl": -20.25,
            "flux": 1000.0 * (i + 1), "mag_inst": -7.5, "snr": 50.0, "flags": 0}


class TestDetectionsAPI(unittest.TestCase):
    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        with app.app_context():
            token = create_access_token(identity=1, additional_claims={"permissions": 1, "username": "u"})
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        self.url = f"/api/tasks/{TASK_ID}/detections"

    def _post(self, body, task_id=TASK_ID):
        return self.app.post(f"/api/tasks/{task_id}/detections", json=body, headers=self.headers)

    @use_repository
    def test_upload_replace_and_get(self, config):
        os.environ["HEVELIUS_DB_NAME"] = config["database"]

        r = self.app.get(self.url, headers=self.headers)
        self.assertEqual(r.status_code, 200)
        data = json.loads(r.data)
        self.assertIsNone(data["frame"])
        self.assertEqual(data["total"], 0)

        r = self._post({"frame": _frame(), "detections": [_det(i) for i in range(3)]})
        self.assertEqual(r.status_code, 200, r.data)
        data = json.loads(r.data)
        self.assertEqual((data["inserted"], data["total"]), (3, 3))

        # Chunked upload appends.
        r = self._post({"append": True, "detections": [_det(5), _det(6)]})
        self.assertEqual(json.loads(r.data)["total"], 5)

        r = self.app.get(self.url + "?limit=2", headers=self.headers)
        data = json.loads(r.data)
        self.assertEqual(data["total"], 5)
        self.assertEqual(len(data["detections"]), 2)
        self.assertEqual(data["frame"]["solver"], "astap")
        self.assertEqual(data["frame"]["wcs"]["CTYPE1"], "RA---TAN")
        self.assertAlmostEqual(data["detections"][0]["x"], 10.0)

        # Re-processing without append replaces everything.
        r = self._post({"frame": _frame(solver="astrometry.net"), "detections": [_det(0)]})
        self.assertEqual(json.loads(r.data)["total"], 1)
        data = json.loads(self.app.get(self.url, headers=self.headers).data)
        self.assertEqual(data["frame"]["solver"], "astrometry.net")
        self.assertEqual(data["total"], 1)

        r = self.app.delete(self.url, headers=self.headers)
        self.assertEqual(r.status_code, 200)
        data = json.loads(self.app.get(self.url, headers=self.headers).data)
        self.assertIsNone(data["frame"])
        self.assertEqual(data["total"], 0)

    @use_repository
    def test_errors(self, config):
        os.environ["HEVELIUS_DB_NAME"] = config["database"]

        self.assertEqual(self._post({"frame": _frame(), "detections": []}, task_id=999999).status_code, 404)
        self.assertEqual(self.app.get("/api/tasks/999999/detections", headers=self.headers).status_code, 404)
        # Append before any upload.
        self.assertEqual(self._post({"append": True, "detections": [_det(0)]}).status_code, 400)
        # Frame missing without append.
        self.assertEqual(self._post({"detections": [_det(0)]}).status_code, 422)
        # Detection without coordinates.
        self.assertEqual(self._post({"frame": _frame(), "detections": [{"x": 1.0}]}).status_code, 422)

    def test_requires_auth(self):
        self.assertEqual(self.app.get(self.url).status_code, 401)


if __name__ == "__main__":
    unittest.main()
