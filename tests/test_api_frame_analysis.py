"""Tests for /api/tasks/{task_id}/analysis and its catalogue upload (schema v28)."""

import gzip
import io
import json
import os
import tempfile
import unittest

from flask_jwt_extended import create_access_token

from hevelius.api import app
from tests.dbtest import use_repository

TASK_ID = 12600  # user 1, scope 1, from tests/test-data.psql


def _analysis(**kw):
    data = {
        "status": "ok",
        "mid_time_jd": 2461204.3203891,
        "catalog_path": r"D:\astro\M31_L_0001.cat.fits",
        "extractor": "sep 1.4.1",
        "n_sources": 41762,
        "fwhm_arcsec": 4.1,
        "runner_version": "0.3.0",
        "solver": "astap",
        "calibration": "dark,flat",
        "ra_center": 10.68,
        "dec_center": 41.27,
        "pixscale": 1.55,
        "rotation": 12.0,
        "fov_x": 4.12,
        "fov_y": 2.75,
        "wcs": {"CTYPE1": "RA---TAN", "CRVAL1": 10.68},
        "bkg_median": 812.0,
        "bkg_rms": 11.5,
        "fwhm_px": 2.65,
        "detect_threshold": 5.0,
    }
    data.update(kw)
    return data


def _fits_gz():
    # Minimal valid FITS header block, gzipped.
    card = "SIMPLE  =                    T".ljust(80) + "END".ljust(80)
    return gzip.compress(card.ljust(2880).encode("ascii"))


class TestFrameAnalysisAPI(unittest.TestCase):
    """Frame analysis summary and catalogue upload."""

    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        with app.app_context():
            token = create_access_token(identity=1, additional_claims={"permissions": 1, "username": "u"})
        self.auth = {"Authorization": f"Bearer {token}"}
        self.headers = dict(self.auth, **{"Content-Type": "application/json"})
        self.url = f"/api/tasks/{TASK_ID}/analysis"
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        os.environ["HEVELIUS_CATALOG_PATH"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("HEVELIUS_CATALOG_PATH", None)
        self.tmp.cleanup()

    def _put_catalog(self, body, task_id=TASK_ID):
        return self.app.put(f"/api/tasks/{task_id}/analysis/catalog", data=body,
                            headers=dict(self.auth, **{"Content-Type": "application/gzip"}))

    @use_repository
    def test_store_replace_catalog_delete(self, config):
        """Full lifecycle: POST, re-POST, PUT catalogue, GET it back, DELETE."""
        os.environ["HEVELIUS_DB_NAME"] = config["database"]

        data = json.loads(self.app.get(self.url, headers=self.headers).data)
        self.assertIsNone(data["analysis"])

        r = self.app.post(self.url, json=_analysis(), headers=self.headers)
        self.assertEqual(r.status_code, 200, r.data)
        a = json.loads(r.data)["analysis"]
        self.assertEqual(a["solver"], "astap")
        self.assertEqual(a["wcs"]["CTYPE1"], "RA---TAN")
        self.assertAlmostEqual(a["mid_time_jd"], 2461204.3203891, places=7)
        self.assertIsNone(a["catalog_server_path"])

        r = self.app.post(self.url, json=_analysis(solver="header", n_sources=5), headers=self.headers)
        a = json.loads(r.data)["analysis"]
        self.assertEqual((a["solver"], a["n_sources"]), ("header", 5))

        body = _fits_gz()
        r = self._put_catalog(body)
        self.assertEqual(r.status_code, 200, r.data)
        expected = os.path.join(self.tmp.name, "1", f"{TASK_ID}.cat.fits.gz")
        self.assertTrue(os.path.isfile(expected))
        a = json.loads(self.app.get(self.url, headers=self.headers).data)["analysis"]
        self.assertEqual(a["catalog_server_path"], expected)

        r = self.app.get(self.url + "/catalog", headers=self.auth)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, body)
        r.close()

        r = self.app.delete(self.url, headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(os.path.exists(expected))
        self.assertIsNone(json.loads(self.app.get(self.url, headers=self.headers).data)["analysis"])
        self.assertEqual(self.app.get(self.url + "/catalog", headers=self.auth).status_code, 404)

    @use_repository
    def test_errors(self, config):
        """Unknown task, bad payloads, catalogue before summary, non-FITS bodies."""
        os.environ["HEVELIUS_DB_NAME"] = config["database"]

        self.assertEqual(self.app.get("/api/tasks/999999/analysis", headers=self.headers).status_code, 404)
        self.assertEqual(self.app.post("/api/tasks/999999/analysis", json=_analysis(),
                                       headers=self.headers).status_code, 404)
        bad = _analysis()
        del bad["mid_time_jd"]
        self.assertEqual(self.app.post(self.url, json=bad, headers=self.headers).status_code, 422)
        self.assertEqual(self.app.post(self.url, json=_analysis(status="great"),
                                       headers=self.headers).status_code, 422)

        self.assertEqual(self._put_catalog(_fits_gz()).status_code, 409)
        self.app.post(self.url, json=_analysis(), headers=self.headers)
        self.assertEqual(self._put_catalog(b"SIMPLE = T").status_code, 400)
        self.assertEqual(self._put_catalog(gzip.compress(b"not fits")).status_code, 400)
        self.assertEqual(self._put_catalog(b"\x1f\x8bgarbage").status_code, 400)
        self.assertEqual(self._put_catalog(io.BytesIO(_fits_gz()).read()).status_code, 200)

    def test_requires_auth(self):
        """No JWT, no access."""
        self.assertEqual(self.app.get(self.url).status_code, 401)
        self.assertEqual(self.app.put(self.url + "/catalog", data=b"x").status_code, 401)


if __name__ == "__main__":
    unittest.main()
