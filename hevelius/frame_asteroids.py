"""
Known asteroids in a solved frame.

Given a plate-solved frame (WCS centre, CD matrix, size in pixels) and the
mid-exposure time, list the catalogue asteroids (from the `asteroids` table,
loaded from MPCORB) that fall inside it, with predicted astrometric RA/Dec,
pixel position, apparent magnitude (HG system) and sky motion.

Reuses the two-body propagation and HG magnitude code from hevelius.asteroid.

Accuracy notes (first version):
  * Pure two-body Kepler propagation from the MPCORB osculating epoch, no
    planetary perturbations. Good to a few arcsec when the elements epoch is
    within a few months of the frame; degrades with |obs - epoch|. Each result
    carries `epoch_age_days` so callers can judge this.
  * Positions are astrometric (light-time corrected, no aberration), i.e.
    directly comparable with a frame solved against Gaia/UCAC. Topocentric
    when the site is known, geocentric otherwise.
"""

# pylint: disable=no-member  # astropy.units attributes are dynamic
from typing import Dict, List, Optional

import numpy as np
from astropy import units as u
from astropy.coordinates import EarthLocation
from astropy.time import Time
from astropy.wcs import WCS

from hevelius.asteroid import (
    _apparent_magnitude_array,
    _earth_heliocentric,
    _ecliptic_to_equatorial,
    _orbit_position_at_jd,
    _unpack_epoch,
)

C_AU_PER_DAY = 173.1446326846693
FETCH_BATCH = 100_000
# Extra radius (deg) around the frame for the cheap geocentric pre-screen, so
# that light-time and topocentric parallax (large for close NEAs) can't push an
# object out of the candidate list before the precise pass.
COARSE_MARGIN_DEG = 1.0
RATE_DT_MIN = 1.0

_ASTEROID_COLS = (
    "id, number, designation, name, epoch, mean_anomaly, perihelion_arg, "
    "ascending_node, inclination, eccentricity, mean_motion, semimajor_axis, "
    "absolute_magnitude, slope_parameter"
)


class FrameError(ValueError):
    """The frame lacks data needed to search it (not solved, no time, ...)."""


def frame_from_task_row(row: Dict) -> Dict:
    """
    Build a frame description from a tasks row (dict of column -> value).

    Raises FrameError when the frame can't be searched.
    """
    ra = row.get("he_solved_ra")
    dec = row.get("he_solved_dec")
    if not row.get("he_solved") or ra is None or dec is None:
        raise FrameError("Frame is not plate-solved (he_solved/he_solved_ra/he_solved_dec missing).")

    width = row.get("he_resx")
    height = row.get("he_resy")
    if not width or not height:
        raise FrameError("Frame size unknown (he_resx/he_resy missing).")

    cd = None
    cd_vals = [row.get(k) for k in ("he_solved_ra_change_x", "he_solved_ra_change_y",
                                    "he_solved_dec_change_x", "he_solved_dec_change_y")]
    if all(v is not None for v in cd_vals) and (cd_vals[0] * cd_vals[3] - cd_vals[1] * cd_vals[2]) != 0:
        cd = [[cd_vals[0], cd_vals[1]], [cd_vals[2], cd_vals[3]]]

    psx = row.get("he_pixscalex")
    psy = row.get("he_pixscaley")
    if cd is None and (not psx or not psy):
        raise FrameError("Frame has neither a CD matrix nor a pixel scale.")

    obs_time = _mid_exposure_time(row)
    if obs_time is None:
        raise FrameError("Observation time unknown (he_obsstart/he_jd missing).")

    # Reference pixel: the runner stores int(CRPIX); fall back to the centre.
    crpix1 = row.get("he_solved_refx") or (width + 1) / 2.0
    crpix2 = row.get("he_solved_refy") or (height + 1) / 2.0

    return {
        "ra": float(ra), "dec": float(dec),
        "crpix": (float(crpix1), float(crpix2)),
        "cd": cd,
        "pixscale_arcsec": (abs(psx) if psx else None, abs(psy) if psy else None),
        "width": int(width), "height": int(height),
        "obs_time": obs_time,
    }


def _mid_exposure_time(row: Dict) -> Optional[Time]:
    """Mid-exposure UTC. DATE-OBS (he_obsstart) is taken as exposure start in UTC."""
    exposure = row.get("he_exposure") or row.get("exposure") or 0.0
    start = row.get("he_obsstart")
    if start is not None:
        t = Time(start, scale="utc")
    elif row.get("he_jd"):
        t = Time(float(row["he_jd"]), format="jd", scale="utc")
    else:
        return None
    return t + (float(exposure) / 2.0) * u.s


def location_for_task(row: Dict) -> Optional[EarthLocation]:
    """Observer location: FITS site (he_site_lat/lon), else the telescope's, else None."""
    lat, lon, alt = row.get("he_site_lat"), row.get("he_site_lon"), None
    if lat is None or lon is None:
        lat, lon, alt = row.get("scope_lat"), row.get("scope_lon"), row.get("scope_alt")
    if lat is None or lon is None:
        return None
    return EarthLocation(lat=lat * u.deg, lon=lon * u.deg, height=(alt or 0) * u.m)  # pylint: disable=no-member


def _make_wcs(frame: Dict) -> Optional[WCS]:
    if frame["cd"] is None:
        return None
    w = WCS(naxis=2)
    w.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    w.wcs.crval = [frame["ra"], frame["dec"]]
    w.wcs.crpix = list(frame["crpix"])
    w.wcs.cd = np.array(frame["cd"], dtype=float)
    return w


def _half_diagonal_deg(frame: Dict) -> float:
    if frame["cd"] is not None:
        cd = np.array(frame["cd"])
        sx = np.hypot(cd[0, 0], cd[1, 0])  # deg / pixel along x
        sy = np.hypot(cd[0, 1], cd[1, 1])
    else:
        sx = frame["pixscale_arcsec"][0] / 3600.0
        sy = frame["pixscale_arcsec"][1] / 3600.0
    return 0.5 * float(np.hypot(frame["width"] * sx, frame["height"] * sy))


def _unit_vector(ra_deg, dec_deg):
    ra, dec = np.radians(ra_deg), np.radians(dec_deg)
    return np.array([np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)])


def _helio_equatorial(el: Dict[str, np.ndarray], jd_tt):
    x, y, z = _orbit_position_at_jd(
        el["epoch_jd"], el["a"], el["e"], el["inc"], el["node"], el["peri"], el["M"], el["n"], jd_tt,
    )
    return _ecliptic_to_equatorial(x, y, z)


def _astrometric(el, t: Time, earth_xyz, obs_xyz):
    """Light-time corrected observer->asteroid vectors and helio vectors (AU)."""
    ex, ey, ez = earth_xyz
    jd_tt = t.tt.jd
    hx, hy, hz = _helio_equatorial(el, jd_tt)
    gx, gy, gz = hx - ex - obs_xyz[0], hy - ey - obs_xyz[1], hz - ez - obs_xyz[2]
    for _ in range(2):  # two light-time iterations are plenty for asteroids
        tau = np.sqrt(gx * gx + gy * gy + gz * gz) / C_AU_PER_DAY
        hx, hy, hz = _helio_equatorial(el, jd_tt - tau)
        gx, gy, gz = hx - ex - obs_xyz[0], hy - ey - obs_xyz[1], hz - ez - obs_xyz[2]
    return (gx, gy, gz), (hx, hy, hz)


def _radec(gx, gy, gz):
    d = np.sqrt(gx * gx + gy * gy + gz * gz)
    ra = np.degrees(np.arctan2(gy, gx)) % 360.0
    dec = np.degrees(np.arcsin(np.clip(gz / d, -1.0, 1.0)))
    return ra, dec, d


def _rows_to_elements(rows, epoch_cache: Dict[str, float]):
    cols = list(zip(*rows))
    el = {
        "id": np.array(cols[0]),
        "number": list(cols[1]),
        "designation": list(cols[2]),
        "name": list(cols[3]),
        "epoch": list(cols[4]),
        "M": np.array(cols[5], dtype=float),
        "peri": np.array(cols[6], dtype=float),
        "node": np.array(cols[7], dtype=float),
        "inc": np.array(cols[8], dtype=float),
        "e": np.array(cols[9], dtype=float),
        "n": np.array(cols[10], dtype=float),
        "a": np.array(cols[11], dtype=float),
        "H": np.array([np.nan if v is None else v for v in cols[12]], dtype=float),
        "G": np.array([np.nan if v is None else v for v in cols[13]], dtype=float),
    }
    for ep in set(el["epoch"]):
        if ep not in epoch_cache:
            epoch_cache[ep] = _unpack_epoch(ep)
    el["epoch_jd"] = np.array([epoch_cache[ep] for ep in el["epoch"]], dtype=float)
    return el


def _subset(el, mask):
    idx = np.nonzero(mask)[0]
    out = {}
    for k, v in el.items():
        out[k] = v[idx] if isinstance(v, np.ndarray) else [v[i] for i in idx]
    return out


def _concat(parts):
    if not parts:
        return None
    out = {}
    for k in parts[0]:
        if isinstance(parts[0][k], np.ndarray):
            out[k] = np.concatenate([p[k] for p in parts])
        else:
            out[k] = [x for p in parts for x in p[k]]
    return out


def find_asteroids_in_frame(  # pylint: disable=too-many-locals,too-many-statements
    conn,
    frame: Dict,
    location: Optional[EarthLocation] = None,
    mag_max: Optional[float] = None,
    margin_px: float = 0.0,
) -> Dict:
    """
    Search the asteroids table for objects inside `frame` at frame["obs_time"].

    Args:
        conn: DB connection.
        frame: as returned by frame_from_task_row().
        location: observer site for topocentric positions (None -> geocentric).
        mag_max: drop objects predicted fainter than this (objects without H are kept).
        margin_px: also include objects up to this many pixels outside the frame edges.

    Returns dict with search metadata and `asteroids` (sorted brightest first).
    """
    t = frame["obs_time"]
    jd_tt = t.tt.jd
    earth = _earth_heliocentric(t)
    earth_xyz = (earth.x.to(u.AU).value, earth.y.to(u.AU).value, earth.z.to(u.AU).value)
    t2 = t + RATE_DT_MIN * u.min
    earth2 = _earth_heliocentric(t2)
    earth2_xyz = (earth2.x.to(u.AU).value, earth2.y.to(u.AU).value, earth2.z.to(u.AU).value)

    if location is not None:
        obs = location.get_gcrs(t).cartesian
        obs_xyz = (obs.x.to(u.AU).value, obs.y.to(u.AU).value, obs.z.to(u.AU).value)
        obs2 = location.get_gcrs(t2).cartesian
        obs2_xyz = (obs2.x.to(u.AU).value, obs2.y.to(u.AU).value, obs2.z.to(u.AU).value)
    else:
        obs_xyz = obs2_xyz = (0.0, 0.0, 0.0)

    wcs = _make_wcs(frame)
    half_diag = _half_diagonal_deg(frame)
    if wcs is None:
        margin_deg = margin_px * max(frame["pixscale_arcsec"]) / 3600.0
    else:
        margin_deg = margin_px * np.sqrt(abs(np.linalg.det(np.array(frame["cd"]))))
    center = _unit_vector(frame["ra"], frame["dec"])
    cos_coarse = np.cos(np.radians(min(180.0, half_diag + margin_deg + COARSE_MARGIN_DEG)))

    # Stage 1: cheap geocentric screen of the whole catalogue in batches.
    cursor = conn.cursor()
    cursor.execute(
        f"SELECT {_ASTEROID_COLS} FROM asteroids "
        "WHERE eccentricity < 1 AND semimajor_axis > 0"
    )
    epoch_cache: Dict[str, float] = {}
    candidates = []
    checked = 0
    while True:
        rows = cursor.fetchmany(FETCH_BATCH)
        if not rows:
            break
        checked += len(rows)
        el = _rows_to_elements(rows, epoch_cache)
        hx, hy, hz = _helio_equatorial(el, jd_tt)
        gx, gy, gz = hx - earth_xyz[0], hy - earth_xyz[1], hz - earth_xyz[2]
        d = np.sqrt(gx * gx + gy * gy + gz * gz)
        cosang = (gx * center[0] + gy * center[1] + gz * center[2]) / d
        mask = cosang >= cos_coarse
        if mask.any():
            candidates.append(_subset(el, mask))
    cursor.close()

    result = {
        "obs_time": t.utc.isot,
        "topocentric": location is not None,
        "fov_shape": "wcs" if wcs is not None else "circle",
        "search_radius_deg": round(half_diag + margin_deg, 4),
        "catalogue_checked": checked,
        "asteroids": [],
    }
    el = _concat(candidates)
    if el is None:
        return result

    # Stage 2: precise astrometric positions for the survivors.
    (gx, gy, gz), (hx, hy, hz) = _astrometric(el, t, earth_xyz, obs_xyz)
    ra, dec, delta = _radec(gx, gy, gz)
    r = np.sqrt(hx * hx + hy * hy + hz * hz)
    cos_phase = (hx * gx + hy * gy + hz * gz) / (r * delta)
    phase = np.degrees(np.arccos(np.clip(cos_phase, -1.0, 1.0)))
    mag = _apparent_magnitude_array(el["H"], el["G"], r, delta, phase)
    mag = np.where(np.isnan(el["H"]), np.nan, mag)

    (g2x, g2y, g2z), _ = _astrometric(el, t2, earth2_xyz, obs2_xyz)
    ra2, dec2, _ = _radec(g2x, g2y, g2z)
    dra = ((ra2 - ra + 180.0) % 360.0 - 180.0) * np.cos(np.radians(dec)) * 3600.0 / RATE_DT_MIN
    ddec = (dec2 - dec) * 3600.0 / RATE_DT_MIN

    if wcs is not None:
        px, py = wcs.all_world2pix(ra, dec, 0)
        inside = (
            (px >= -0.5 - margin_px) & (px <= frame["width"] - 0.5 + margin_px)
            & (py >= -0.5 - margin_px) & (py <= frame["height"] - 0.5 + margin_px)
        )
        # TAN projection is two-valued: reject the antipodal hemisphere.
        inside &= (gx * center[0] + gy * center[1] + gz * center[2]) > 0
    else:
        px = py = np.full(len(ra), np.nan)
        cosang = (gx * center[0] + gy * center[1] + gz * center[2]) / delta
        inside = cosang >= np.cos(np.radians(half_diag + margin_deg))

    if mag_max is not None:
        inside &= np.isnan(mag) | (mag <= mag_max)

    out: List[Dict] = []
    for i in np.nonzero(inside)[0]:
        m = None if np.isnan(mag[i]) else round(float(mag[i]), 2)
        out.append({
            "asteroid_id": int(el["id"][i]),
            "number": el["number"][i],
            "designation": el["designation"][i],
            "name": el["name"][i],
            "ra": round(float(ra[i]), 6),
            "dec": round(float(dec[i]), 6),
            "x": None if np.isnan(px[i]) else round(float(px[i]), 1),
            "y": None if np.isnan(py[i]) else round(float(py[i]), 1),
            "apparent_magnitude": m,
            "absolute_magnitude": None if np.isnan(el["H"][i]) else float(el["H"][i]),
            "r_au": round(float(r[i]), 4),
            "delta_au": round(float(delta[i]), 4),
            "phase_deg": round(float(phase[i]), 2),
            "rate_ra_arcsec_min": round(float(dra[i]), 3),
            "rate_dec_arcsec_min": round(float(ddec[i]), 3),
            "rate_arcsec_min": round(float(np.hypot(dra[i], ddec[i])), 3),
            "motion_pa_deg": round(float(np.degrees(np.arctan2(dra[i], ddec[i])) % 360.0), 1),
            "elements_epoch": el["epoch"][i],
            "epoch_age_days": round(float(t.tt.jd - el["epoch_jd"][i]), 1),
        })
    out.sort(key=lambda a: (a["apparent_magnitude"] is None, a["apparent_magnitude"] or 0.0))
    result["asteroids"] = out
    return result
