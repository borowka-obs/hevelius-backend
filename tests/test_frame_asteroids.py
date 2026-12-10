"""Tests for listing known asteroids inside a solved frame (GET /api/tasks/<id>/asteroids)."""

# pylint: disable=no-member,missing-class-docstring,missing-function-docstring,too-many-arguments,too-many-positional-arguments
import json
import os
import unittest

import numpy as np
from astropy import units as u
from astropy.coordinates import get_sun
from astropy.time import Time
from flask_jwt_extended import create_access_token

from hevelius import asteroid, db, frame_asteroids
from hevelius.api import app
from tests.dbtest import use_repository

OBS_START = "2026-12-10 22:00:00"
EXPOSURE = 120.0
EPOCH_PACKED = "K26CA"  # 2026 Dec 10.0 TT
OBLIQUITY = np.radians(23.4392911)
GAUSS_N = 0.9856076686  # deg/day for a = 1 AU


def _earth_ecliptic_longitude(t):
    e = asteroid._earth_heliocentric(t)  # pylint: disable=protected-access
    x, y, z = e.x.to(u.AU).value, e.y.to(u.AU).value, e.z.to(u.AU).value
    ye = y * np.cos(OBLIQUITY) + z * np.sin(OBLIQUITY)
    return np.degrees(np.arctan2(ye, x)) % 360.0


def _ecliptic_to_radec(lon_deg, lat_deg=0.0):
    lon, lat = np.radians(lon_deg), np.radians(lat_deg)
    x = np.cos(lat) * np.cos(lon)
    y = np.cos(lat) * np.sin(lon)
    z = np.sin(lat)
    yq = y * np.cos(OBLIQUITY) - z * np.sin(OBLIQUITY)
    zq = y * np.sin(OBLIQUITY) + z * np.cos(OBLIQUITY)
    return np.degrees(np.arctan2(yq, x)) % 360.0, np.degrees(np.arcsin(zq))


def _expected_radec(helio_lon_deg, a_au, t):
    """Independent astrometric RA/Dec of a circular ecliptic orbit, with light-time."""
    e = asteroid._earth_heliocentric(t)  # pylint: disable=protected-access
    e_vec = np.array([e.x.to(u.AU).value, e.y.to(u.AU).value, e.z.to(u.AU).value])
    n = GAUSS_N / a_au ** 1.5
    tau = 0.0
    for _ in range(3):
        lon = np.radians(helio_lon_deg - n * tau)
        ecl = np.array([np.cos(lon), np.sin(lon), 0.0]) * a_au
        a_vec = np.array([ecl[0], ecl[1] * np.cos(OBLIQUITY), ecl[1] * np.sin(OBLIQUITY)])
        g = a_vec - e_vec
        tau = np.linalg.norm(g) / 173.1446326846693
    ra = np.degrees(np.arctan2(g[1], g[0])) % 360.0
    dec = np.degrees(np.arcsin(g[2] / np.linalg.norm(g)))
    return ra, dec


def _circular_orbit_at(helio_lon_deg, a_au, t_mid):
    """Elements of a circular, ecliptic orbit placing the body at helio_lon_deg at t_mid."""
    n = GAUSS_N / a_au ** 1.5
    epoch_jd = asteroid._unpack_epoch(EPOCH_PACKED)  # pylint: disable=protected-access
    m_epoch = (helio_lon_deg - n * (t_mid.tt.jd - epoch_jd)) % 360.0
    return m_epoch, n


class TestEarthPosition(unittest.TestCase):
    def test_sun_direction_matches_astropy(self):
        """Regression: Earth's heliocentric vector must be non-zero and point away from the Sun."""
        t = Time(OBS_START)
        e = asteroid._earth_heliocentric(t)  # pylint: disable=protected-access
        dist = np.sqrt(e.x ** 2 + e.y ** 2 + e.z ** 2).to(u.AU).value
        self.assertAlmostEqual(dist, 0.985, delta=0.02)
        ra, dec = asteroid._xyz_to_radec(  # pylint: disable=protected-access
            -e.x.value, -e.y.value, -e.z.value)
        sun = get_sun(t)
        # get_sun is apparent (includes ~20" aberration); allow 1 arcmin.
        self.assertLess(abs(ra - sun.ra.deg) * np.cos(np.radians(dec)), 1 / 60)
        self.assertLess(abs(dec - sun.dec.deg), 1 / 60)


class TestUnpackEpoch(unittest.TestCase):
    def test_packed_dates(self):
        f = asteroid._unpack_epoch  # pylint: disable=protected-access
        self.assertEqual(f("K2555"), 2460800.5)   # 2025 May 5.0 TT
        self.assertEqual(f("K01AM"), 2452204.5)   # 2001 Oct 22.0
        self.assertEqual(f("J9611"), 2450083.5)   # 1996 Jan 1.0
        self.assertEqual(f("bogus"), 2451545.0)


class TestFrameFromTaskRow(unittest.TestCase):
    def _row(self, **kw):
        row = {
            "he_solved": 1, "he_solved_ra": 100.0, "he_solved_dec": 20.0,
            "he_solved_refx": 1000, "he_solved_refy": 500,
            "he_pixscalex": -1.0, "he_pixscaley": 1.0,
            "he_solved_ra_change_x": -1 / 3600, "he_solved_ra_change_y": 0.0,
            "he_solved_dec_change_x": 0.0, "he_solved_dec_change_y": 1 / 3600,
            "he_resx": 2000, "he_resy": 1000,
            "he_obsstart": OBS_START, "he_exposure": EXPOSURE,
        }
        row.update(kw)
        return row

    def test_mid_exposure(self):
        frame = frame_asteroids.frame_from_task_row(self._row())
        self.assertEqual(frame["obs_time"].utc.isot, "2026-12-10T22:01:00.000")
        self.assertIsNotNone(frame["cd"])

    def test_unsolved(self):
        with self.assertRaises(frame_asteroids.FrameError):
            frame_asteroids.frame_from_task_row(self._row(he_solved=0))

    def test_no_time(self):
        with self.assertRaises(frame_asteroids.FrameError):
            frame_asteroids.frame_from_task_row(self._row(he_obsstart=None))

    def test_no_cd_falls_back_to_circle(self):
        frame = frame_asteroids.frame_from_task_row(self._row(
            he_solved_ra_change_x=None, he_solved_ra_change_y=None,
            he_solved_dec_change_x=None, he_solved_dec_change_y=None))
        self.assertIsNone(frame["cd"])


class TestTaskAsteroidsApi(unittest.TestCase):
    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        with app.app_context():
            token = create_access_token(identity=1, additional_claims={'permissions': 1, 'username': 'test_user'})
        self.headers = {'Authorization': f'Bearer {token}'}
        self.t_mid = Time(OBS_START) + (EXPOSURE / 2) * u.s

    def _insert_asteroid(self, cnx, designation, helio_lon, a_au, h_mag, number=None):
        m_epoch, n = _circular_orbit_at(helio_lon, a_au, self.t_mid)
        db.run_query(cnx, """
            INSERT INTO asteroids (number, designation, name, epoch, mean_anomaly, perihelion_arg,
                ascending_node, inclination, eccentricity, mean_motion, semimajor_axis,
                absolute_magnitude, slope_parameter)
            VALUES (%s, %s, NULL, %s, %s, 0, 0, 0, 0, %s, %s, %s, 0.15)
        """, (number, designation, EPOCH_PACKED, float(m_epoch), float(n), a_au, h_mag))

    def _insert_task(self, cnx, task_id, ra, dec, solved=1, cd=True):
        scale = 2.0 / 3600  # 2"/px, north up, east left
        db.run_query(cnx, """
            INSERT INTO tasks (task_id, user_id, scope_id, object, state, he_solved,
                he_solved_ra, he_solved_dec, he_solved_refx, he_solved_refy,
                he_pixscalex, he_pixscaley,
                he_solved_ra_change_x, he_solved_ra_change_y,
                he_solved_dec_change_x, he_solved_dec_change_y,
                he_resx, he_resy, he_obsstart, he_exposure)
            VALUES (%s, 1, 1, 'field', 6, %s, %s, %s, 1000, 750, -2.0, 2.0,
                    %s, 0, 0, %s, 2000, 1500, %s, %s)
        """, (task_id, solved, float(ra), float(dec),
              -scale if cd else None, scale if cd else None, OBS_START, EXPOSURE))

    @use_repository
    def test_opposition_asteroid_found_at_centre(self, config):
        os.environ['HEVELIUS_DB_NAME'] = config['database']
        try:
            lon_e = _earth_ecliptic_longitude(self.t_mid)
            # At opposition the asteroid is in the antisolar direction = Earth's helio longitude.
            ra, dec = _ecliptic_to_radec(lon_e)
            cnx = db.connect()
            self._insert_asteroid(cnx, 'TOPPO', lon_e, 2.0, 12.0)
            # Same orbit 10 deg further along: well outside a ~1.1 x 0.8 deg frame.
            self._insert_asteroid(cnx, 'TAWAY', lon_e + 10.0, 2.0, 12.0)
            self._insert_task(cnx, 990001, ra, dec)
            cnx.close()

            resp = self.app.get('/api/tasks/990001/asteroids', headers=self.headers)
            self.assertEqual(resp.status_code, 200, resp.data)
            data = json.loads(resp.data)
            self.assertEqual(data['fov_shape'], 'wcs')
            self.assertFalse(data['topocentric'])  # test scope has no site
            names = [a['designation'] for a in data['asteroids']]
            self.assertEqual(names, ['TOPPO'])
            a = data['asteroids'][0]
            # Reference pixel is (999, 749) 0-based; light-time (~8 min at 1 AU)
            # shifts the asteroid ~10 px from the geometric antisolar point.
            self.assertGreater(np.hypot(a['x'] - 999.0, a['y'] - 749.0), 3.0)
            exp_ra, exp_dec = _expected_radec(lon_e, 2.0, self.t_mid)
            self.assertLess(abs(a['ra'] - exp_ra) * 3600 * np.cos(np.radians(exp_dec)), 0.5)
            self.assertLess(abs(a['dec'] - exp_dec) * 3600, 0.5)
            self.assertAlmostEqual(a['delta_au'], 2.0 - 0.985, delta=0.02)
            self.assertLess(a['phase_deg'], 1.0)
            # H + 5 log10(r * delta) at ~zero phase: 12 + 5 log10(2 * 1.015) ~ 13.5
            self.assertAlmostEqual(a['apparent_magnitude'], 13.54, delta=0.15)
            # Retrograde (westward) motion at opposition: RA rate negative.
            self.assertLess(a['rate_ra_arcsec_min'], 0)

            # Magnitude cut drops it.
            resp = self.app.get('/api/tasks/990001/asteroids?mag_max=13', headers=self.headers)
            self.assertEqual(json.loads(resp.data)['asteroids'], [])
        finally:
            os.environ.pop('HEVELIUS_DB_NAME')

    @use_repository
    def test_quadrature_uses_geocentric_direction(self, config):
        """Heliocentric and geocentric directions differ a lot here; the frame is on the geocentric one."""
        os.environ['HEVELIUS_DB_NAME'] = config['database']
        try:
            lon_e = _earth_ecliptic_longitude(self.t_mid)
            a_au, helio_lon = 2.5, lon_e + 60.0
            e_vec = np.array([np.cos(np.radians(lon_e)), np.sin(np.radians(lon_e))]) * 0.985
            a_vec = np.array([np.cos(np.radians(helio_lon)), np.sin(np.radians(helio_lon))]) * a_au
            g = a_vec - e_vec
            geo_lon = np.degrees(np.arctan2(g[1], g[0])) % 360.0
            ra, dec = _ecliptic_to_radec(geo_lon)
            cnx = db.connect()
            self._insert_asteroid(cnx, 'TQUAD', helio_lon, a_au, 10.0)
            self._insert_task(cnx, 990002, ra, dec)
            ra_h, dec_h = _ecliptic_to_radec(helio_lon)
            self._insert_task(cnx, 990003, ra_h, dec_h)
            cnx.close()

            data = json.loads(self.app.get('/api/tasks/990002/asteroids', headers=self.headers).data)
            self.assertEqual([a['designation'] for a in data['asteroids']], ['TQUAD'])
            # Earth distance approximated as 0.985 AU in the expectation: allow ~1 arcmin (30 px).
            self.assertAlmostEqual(data['asteroids'][0]['x'], 999.0, delta=30)

            data = json.loads(self.app.get('/api/tasks/990003/asteroids', headers=self.headers).data)
            self.assertEqual(data['asteroids'], [])
        finally:
            os.environ.pop('HEVELIUS_DB_NAME')

    @use_repository
    def test_circle_fallback_without_cd(self, config):
        os.environ['HEVELIUS_DB_NAME'] = config['database']
        try:
            lon_e = _earth_ecliptic_longitude(self.t_mid)
            ra, dec = _ecliptic_to_radec(lon_e)
            cnx = db.connect()
            self._insert_asteroid(cnx, 'TOPPO', lon_e, 2.0, 12.0)
            self._insert_task(cnx, 990004, ra, dec, cd=False)
            cnx.close()
            data = json.loads(self.app.get('/api/tasks/990004/asteroids', headers=self.headers).data)
            self.assertEqual(data['fov_shape'], 'circle')
            self.assertEqual(len(data['asteroids']), 1)
            self.assertIsNone(data['asteroids'][0]['x'])
        finally:
            os.environ.pop('HEVELIUS_DB_NAME')

    @use_repository
    def test_errors(self, config):
        os.environ['HEVELIUS_DB_NAME'] = config['database']
        try:
            cnx = db.connect()
            self._insert_task(cnx, 990005, 10.0, 10.0, solved=0)
            cnx.close()
            self.assertEqual(self.app.get('/api/tasks/990005/asteroids', headers=self.headers).status_code, 400)
            self.assertEqual(self.app.get('/api/tasks/999999/asteroids', headers=self.headers).status_code, 404)
        finally:
            os.environ.pop('HEVELIUS_DB_NAME')

    def test_unauthorized(self):
        self.assertEqual(self.app.get('/api/tasks/1/asteroids').status_code, 401)


if __name__ == '__main__':
    unittest.main()
