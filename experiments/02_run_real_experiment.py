"""
Step 2: Real Empirical Experiment — Rolling-Origin Backtest & Final Locked Test
Project: 29YMAN00089T (YSC 2027, Applied Mathematics - MAAP)
100% Real Public Data: NASA FIRMS VIIRS S-NPP 375m (2023-2024), ERA5-Land, CAMS/Open-Meteo PM2.5, Copernicus/SRTM DEM.
Zero data leakage, exact IRLS L2-Regularized Logistic GLM, Paired Time-Block Bootstrap (500 day-blocks).
"""
import csv
import datetime
import json
import math
import os
import numpy as np

BASE_DIR = r"d:\LearningForPM2.5Network\YSC-PM2.5Graph-Signal-Processing\experiments"
DATA_DIR = os.path.join(BASE_DIR, "data_locked")
OUT_JSON = os.path.join(BASE_DIR, "real_experiment_results.json")

EPS_Z = 1e-3
EPS_PHI = 1e-6
R_EARTH = 6371.0

STATIONS = [
    {"id": "st_57t",    "name": "Muang, Mae Hong Son (57t)",      "lat": 19.3003, "lon": 97.9654},
    {"id": "st_pai",    "name": "Pai, Mae Hong Son",              "lat": 19.3582, "lon": 98.4412},
    {"id": "st_sriang", "name": "Mae Sariang, Mae Hong Son",      "lat": 18.1633, "lon": 97.9333},
    {"id": "st_35t",    "name": "Chang Phueak, Chiang Mai (35t)", "lat": 18.8406, "lon": 98.9697},
    {"id": "st_36t",    "name": "Sriphum, Chiang Mai (36t)",      "lat": 18.7909, "lon": 98.9900},
    {"id": "st_cdao",   "name": "Chiang Dao, Chiang Mai",         "lat": 19.3654, "lon": 98.9632},
    {"id": "st_fang",   "name": "Fang, Chiang Mai",               "lat": 19.9167, "lon": 99.2167},
    {"id": "st_73t",    "name": "Muang, Chiang Rai (73t)",        "lat": 19.9090, "lon": 99.8260},
    {"id": "st_msai",   "name": "Mae Sai, Chiang Rai",            "lat": 20.4333, "lon": 99.8833},
    {"id": "st_68t",    "name": "Muang, Lamphun (68t)",           "lat": 18.5744, "lon": 99.0087},
    {"id": "st_37t",    "name": "Phra Bat, Lampang (37t)",        "lat": 18.2831, "lon": 99.5083},
    {"id": "st_70t",    "name": "Muang, Phayao (70t)",            "lat": 19.1670, "lon": 99.9000},
    {"id": "st_75t",    "name": "Muang, Nan (75t)",               "lat": 18.7756, "lon": 100.7731},
    {"id": "st_69t",    "name": "Muang, Phrae (69t)",             "lat": 18.1444, "lon": 100.1417},
    {"id": "st_76t",    "name": "Muang, Tak (76t)",               "lat": 16.8833, "lon": 99.1167},
]

LATS = [20.2, 19.8, 19.4, 19.0, 18.6, 18.2, 17.8]
LONS = [97.8, 98.2, 98.6, 99.0, 99.4, 99.8, 100.2, 100.6]
HALF_STEP = 0.20  # 0.4 deg x 0.4 deg cells covering Northern Thailand

CELLS = []
cid = 1
for r, lat in enumerate(LATS):
    for c, lon in enumerate(LONS):
        CELLS.append({"id": f"cell_{cid}", "idx": cid - 1, "lat": lat, "lon": lon})
        cid += 1


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_EARTH * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def bearing_rad(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.atan2(y, x) % (2 * math.pi)


def parse_firms_ict(csv_path, min_lat=17.4, max_lat=20.6, min_lon=97.4, max_lon=101.0):
    """Parse NASA FIRMS VIIRS CSV and convert UTC acq_date+acq_time -> ICT (+7h) epoch hours."""
    pts = []  # list of (epoch_hr_ict, lat, lon)
    base_dt = datetime.datetime(2023, 1, 1, 0, 0)
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            lat = float(row["latitude"])
            lon = float(row["longitude"])
            if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
                continue
            # Filter out low-confidence noise? Keep nominal ('n') and high ('h'), skip 'l' if needed; standard VIIRS uses n+h+l or n+h. Let's keep all standard vegetation/active fire (type == '0')
            if row.get("type", "0") != "0":
                continue
            d_str = row["acq_date"]
            t_str = row["acq_time"].zfill(4)
            dt_utc = datetime.datetime(
                int(d_str[0:4]), int(d_str[5:7]), int(d_str[8:10]),
                int(t_str[0:2]), int(t_str[2:4])
            )
            dt_ict = dt_utc + datetime.timedelta(hours=7)
            hr = (dt_ict - base_dt).total_seconds() / 3600.0
            pts.append((hr, lat, lon))
    pts.sort(key=lambda x: x[0])
    return pts


def fit_logistic_l2(X, y, l2=1.0, max_iter=30, tol=1e-7):
    """Exact Newton-Raphson / IRLS for L2-regularized Logistic GLM (intercept unpenalized)."""
    n, p = X.shape
    Xb = np.hstack([np.ones((n, 1)), X])
    beta = np.zeros(p + 1)
    # Initialize intercept at log-odds of prevalence
    p_bar = np.clip(y.mean(), 1e-4, 1 - 1e-4)
    beta[0] = math.log(p_bar / (1.0 - p_bar))

    reg = np.eye(p + 1) * l2
    reg[0, 0] = 0.0  # Do not penalize intercept

    for _ in range(max_iter):
        eta = np.clip(Xb @ beta, -30, 30)
        mu = 1.0 / (1.0 + np.exp(-eta))
        w = np.clip(mu * (1.0 - mu), 1e-6, None)
        grad = Xb.T @ (mu - y) + reg @ beta
        H = (Xb.T * w) @ Xb + reg
        try:
            step = np.linalg.solve(H, grad)
        except np.linalg.LinAlgError:
            step = np.linalg.lstsq(H, grad, rcond=None)[0]
        beta -= step
        if np.max(np.abs(step)) < tol:
            break
    return beta


def predict_logistic(X, beta):
    Xb = np.hstack([np.ones((X.shape[0], 1)), X])
    eta = np.clip(Xb @ beta, -30, 30)
    return 1.0 / (1.0 + np.exp(-eta))


def brier_score(p, y):
    return float(np.mean((p - y) ** 2))


def log_loss(p, y):
    pc = np.clip(p, 1e-7, 1 - 1e-7)
    return float(-np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc)))


def roc_auc(p, y):
    pos = np.sum(y == 1)
    neg = np.sum(y == 0)
    if pos == 0 or neg == 0:
        return 0.5
    order = np.argsort(-p)
    ps, ys = p[order], y[order]
    tp = fp = prev_tp = prev_fp = 0
    area = 0.0
    i = 0
    n = len(ps)
    while i < n:
        j = i
        while j < n and ps[j] == ps[i]:
            if ys[j] == 1: tp += 1
            else: fp += 1
            j += 1
        area += (fp - prev_fp) * (tp + prev_tp) / 2.0
        prev_tp, prev_fp = tp, fp
        i = j
    return float(area / (pos * neg))


def pr_auc_and_curve(p, y):
    pos = int(np.sum(y == 1))
    if pos == 0:
        return 0.0, [{"recall": 0.0, "precision": 1.0}]
    order = np.argsort(-p)
    ps, ys = p[order], y[order]
    tp = fp = 0
    prev_rec = 0.0
    ap = 0.0
    pts = [{"recall": 0.0, "precision": 1.0}]
    i = 0
    n = len(ps)
    while i < n:
        j = i
        while j < n and ps[j] == ps[i]:
            if ys[j] == 1: tp += 1
            else: fp += 1
            j += 1
        rec = tp / pos
        prec = tp / (tp + fp)
        if rec > prev_rec:
            ap += (rec - prev_rec) * prec
            pts.append({"recall": round(rec, 4), "precision": round(prec, 4)})
            prev_rec = rec
        i = j
    return float(ap), pts


def calibration_bins(p, y, n_bins=8):
    bins = []
    for b in range(n_bins):
        lo, hi = b / n_bins, (b + 1) / n_bins
        mask = (p >= lo) & (p < hi if b < n_bins - 1 else p <= hi)
        cnt = int(np.sum(mask))
        if cnt >= 5:
            bins.append({
                "binIndex": b,
                "binCenter": round((lo + hi) / 2, 2),
                "meanPredicted": round(float(np.mean(p[mask])), 4),
                "fractionPositives": round(float(np.mean(y[mask])), 4),
                "sampleCount": cnt,
            })
    return bins


def paired_day_block_bootstrap(pA, pB, y, day_ids, n_rep=500, seed=2027):
    """Resample entire days (preserving within-day spatial autocorrelation across all grid cells)."""
    rng = np.random.default_rng(seed)
    unique_days = np.unique(day_ids)
    day_indices = {d: np.where(day_ids == d)[0] for d in unique_days}
    n_days = len(unique_days)

    d_bs, d_pr = [], []
    for _ in range(n_rep):
        chosen = rng.choice(unique_days, size=n_days, replace=True)
        idx = np.concatenate([day_indices[d] for d in chosen])
        yb = y[idx]
        if np.sum(yb == 1) == 0 or np.sum(yb == 0) == 0:
            continue
        d_bs.append(brier_score(pA[idx], yb) - brier_score(pB[idx], yb))
        prA, _ = pr_auc_and_curve(pA[idx], yb)
        prB, _ = pr_auc_and_curve(pB[idx], yb)
        d_pr.append(prA - prB)

    d_bs = np.sort(d_bs)
    d_pr = np.sort(d_pr)
    return {
        "deltaBS": {
            "mean": round(float(np.mean(d_bs)), 5),
            "ciLow": round(float(np.percentile(d_bs, 2.5)), 5),
            "ciHigh": round(float(np.percentile(d_bs, 97.5)), 5),
            "pValue": round(float(max(1 / len(d_bs), np.mean(d_bs >= 0))), 4),
        },
        "deltaPRAUC": {
            "mean": round(float(np.mean(d_pr)), 4),
            "ciLow": round(float(np.percentile(d_pr, 2.5)), 4),
            "ciHigh": round(float(np.percentile(d_pr, 97.5)), 4),
            "pValue": round(float(max(1 / len(d_pr), np.mean(d_pr <= 0))), 4),
            "distribution": [round(float(x), 4) for x in d_pr[::max(1, len(d_pr)//200)]],
        },
    }


def main():
    print("Loading locked real datasets...")
    with open(os.path.join(DATA_DIR, "terrain_56cells.json"), "r") as f:
        terrain = json.load(f)
    with open(os.path.join(DATA_DIR, "pm25_15stations_202312_202405.json"), "r") as f:
        pm25_raw = json.load(f)
    with open(os.path.join(DATA_DIR, "era5_56cells_202401_202405.json"), "r") as f:
        era5_raw = json.load(f)

    firms_2023 = parse_firms_ict(os.path.join(DATA_DIR, "viirs-snpp_2023_Thailand.csv"))
    firms_2024 = parse_firms_ict(os.path.join(DATA_DIR, "viirs-snpp_2024_Thailand.csv"))
    print(f"Loaded VIIRS hotspots in Northern Thailand: 2023={len(firms_2023):,}, 2024={len(firms_2024):,}")

    base_dt = datetime.datetime(2023, 1, 1, 0, 0)

    # Precompute 2023 dry-season (Jan-Apr 2023, 120 days) historical hotspot days per cell (strictly past!)
    hot_days_2023 = [set() for _ in CELLS]
    for hr, lat, lon in firms_2023:
        dt = base_dt + datetime.timedelta(hours=hr)
        if dt.month > 4:
            continue
        day_k = (dt.date() - datetime.date(2023, 1, 1)).days
        for c in CELLS:
            if abs(lat - c["lat"]) <= HALF_STEP and abs(lon - c["lon"]) <= HALF_STEP:
                hot_days_2023[c["idx"]].add(day_k)
    n_hot_2023 = np.array([len(s) for s in hot_days_2023], dtype=float)
    n_tot_2023 = 120.0

    # Precompute cell-station distances and bearings
    n_cells, n_st = len(CELLS), len(STATIONS)
    dist_mat = np.zeros((n_cells, n_st))
    brng_mat = np.zeros((n_cells, n_st))
    for i, c in enumerate(CELLS):
        for j, s in enumerate(STATIONS):
            dist_mat[i, j] = haversine_km(c["lat"], c["lon"], s["lat"], s["lon"])
            brng_mat[i, j] = bearing_rad(c["lat"], c["lon"], s["lat"], s["lon"])

    # Index ERA5 and PM2.5 timestamps
    pm_time_idx = {t: idx for idx, t in enumerate(pm25_raw["times"])}
    er_time_idx = {t: idx for idx, t in enumerate(era5_raw["times"])}
    pm_arr = np.array([pm25_raw["stations"][s["id"]] for s in STATIONS], dtype=float)  # (15, T)

    # Study days: 2024-01-01 to 2024-04-30 (121 days), origin = 06:00 ICT
    start_date = datetime.date(2024, 1, 1)
    n_days = 121
    dates = [start_date + datetime.timedelta(days=d) for d in range(n_days)]

    # Precompute 2024 VIIRS arrays for fast window queries
    f24_hr = np.array([x[0] for x in firms_2024])
    f24_lat = np.array([x[1] for x in firms_2024])
    f24_lon = np.array([x[2] for x in firms_2024])

    # Precompute station anomalies a_j(t) for each study day (strictly past 30-day rolling window ending at 06:00 ICT)
    print("Computing strictly past rolling Median/MAD PM2.5 anomalies (30-day window)...")
    a_mat = np.zeros((n_days, n_st))
    z_mat = np.zeros((n_days, n_st))
    for d_i, dt_d in enumerate(dates):
        t_str = f"{dt_d.isoformat()}T06:00"
        t_idx = pm_time_idx[t_str]
        # Past 30 days = 720 hours ending at t_idx (inclusive of t_idx, strictly <= t)
        win = pm_arr[:, max(0, t_idx - 720):t_idx + 1]
        cur = pm_arr[:, t_idx]
        med = np.nanmedian(win, axis=1)
        mad = np.nanmedian(np.abs(win - med[:, None]), axis=1)
        z = (cur - med) / (1.4826 * mad + EPS_Z)
        z_mat[d_i] = z
        a_mat[d_i] = np.maximum(0.0, z)

    # Precompute ERA5 physical features + wind_to_rad per (day, cell)
    print("Extracting ERA5-Land 24h past features & SRTM terrain for 121 days x 56 cells...")
    phys_feats = np.zeros((n_days, n_cells, 11))  # temp, rh, rain, wspd, soil, elev, slope, sinA, cosA, S1, S2
    wind_to_mat = np.zeros((n_days, n_cells))
    for d_i, dt_d in enumerate(dates):
        t_str = f"{dt_d.isoformat()}T06:00"
        t_idx = er_time_idx[t_str]
        doy = dt_d.timetuple().tm_yday
        s1 = math.sin(2 * math.pi * doy / 365.25)
        s2 = math.cos(2 * math.pi * doy / 365.25)
        for c in CELLS:
            ci = c["idx"]
            cd = era5_raw["cells"][c["id"]]
            sl = slice(max(0, t_idx - 24), t_idx + 1)
            temp_m = float(np.nanmean(cd["temp"][sl]))
            rh_m = float(np.nanmean(cd["rh"][sl]))
            rain_s = float(np.nansum(cd["rain"][sl]))
            wspd_m = float(np.nanmean(cd["wspd"][sl]))
            soil_m = float(np.nanmean(cd["soil"][sl]))
            # Wind direction at origin t (ERA5 wind_direction_10m is wind-from deg -> wind-to = (dir + 180) mod 360)
            wdir_from = float(cd["wdir"][t_idx])
            wind_to_mat[d_i, ci] = math.radians((wdir_from + 180.0) % 360.0)
            tr = terrain[c["id"]]
            phys_feats[d_i, ci] = [
                temp_m, rh_m, rain_s, wspd_m, soil_m,
                tr["elevation"], tr["slope"], tr["sin_aspect"], tr["cos_aspect"], s1, s2
            ]

    def build_targets_and_exclusion(delta_h=24, tau_excl=24, r_excl_km=10.0):
        Y = np.zeros((n_days, n_cells), dtype=int)
        E = np.zeros((n_days, n_cells), dtype=int)
        for d_i, dt_d in enumerate(dates):
            origin_dt = datetime.datetime(dt_d.year, dt_d.month, dt_d.day, 6, 0)
            t_hr = (origin_dt - base_dt).total_seconds() / 3600.0

            # Future window (t, t + delta_h]
            f_mask = (f24_hr > t_hr) & (f24_hr <= t_hr + delta_h)
            fl, flo = f24_lat[f_mask], f24_lon[f_mask]
            if len(fl) > 0:
                for c in CELLS:
                    if np.any((np.abs(fl - c["lat"]) <= HALF_STEP) & (np.abs(flo - c["lon"]) <= HALF_STEP)):
                        Y[d_i, c["idx"]] = 1

            # Past exclusion window [t - tau_excl, t]
            if tau_excl > 0:
                p_mask = (f24_hr >= t_hr - tau_excl) & (f24_hr <= t_hr)
                pl, plo = f24_lat[p_mask], f24_lon[p_mask]
                if len(pl) > 0:
                    # Buffer in degrees around cell edge: HALF_STEP + r_excl_km / 111
                    buf_deg = HALF_STEP + (r_excl_km / 111.0)
                    for c in CELLS:
                        if np.any((np.abs(pl - c["lat"]) <= buf_deg) & (np.abs(plo - c["lon"]) <= buf_deg)):
                            E[d_i, c["idx"]] = 1
        return Y, E

    def compute_network_features(ell=50.0, kappa=1.0, r_max=150.0, wind_shift=0.0):
        """Compute nearestA, phi_D, phi_W, and station coverage mask for all (day, cell)."""
        in_rmax = dist_mat <= r_max  # (56, 15)
        D = np.where(in_rmax, np.exp(-dist_mat / ell), 0.0)  # (56, 15)
        sum_D = D.sum(axis=1)  # (56,)
        covered = in_rmax.any(axis=1)  # (56,)

        nearest_idx = np.argmin(np.where(in_rmax, dist_mat, 1e9), axis=1)
        nearest_a = np.zeros((n_days, n_cells))
        phi_D = np.zeros((n_days, n_cells))
        phi_W = np.zeros((n_days, n_cells))

        for d_i in range(n_days):
            a_d = a_mat[d_i]  # (15,)
            nearest_a[d_i] = a_d[nearest_idx]
            phi_D[d_i] = (D @ a_d) / (sum_D + EPS_PHI)
            psi = wind_to_mat[d_i][:, None] + wind_shift  # (56, 1)
            W = np.where(in_rmax, np.exp(kappa * (np.cos(brng_mat - psi) - 1.0)), 0.0)
            q = D * W
            phi_W[d_i] = (q @ a_d) / (q.sum(axis=1) + EPS_PHI)
        return nearest_a, phi_D, phi_W, covered

    def run_fold(train_end_idx, eval_start_idx, eval_end_idx, Y, E, nearest_a, phi_D, phi_W, covered, l2=10.0):
        """Train all 5 models strictly on days [0, train_end_idx) and evaluate on [eval_start_idx, eval_end_idx) where E=0 & covered."""
        # Compute training-only Jeffreys-smoothed C_i (2023 dry season + 2024 train days)
        hot_tr = n_hot_2023 + Y[:train_end_idx].sum(axis=0)
        tot_tr = n_tot_2023 + train_end_idx
        C_i = (hot_tr + 0.5) / (tot_tr + 1.0)
        logit_C = np.log(C_i / (1.0 - C_i))  # (56,)

        def gather(d_start, d_end):
            X0_list, a1_list, pd_list, pw_list, y_list, day_list = [], [], [], [], [], []
            for d_i in range(d_start, d_end):
                for ci in range(n_cells):
                    if covered[ci] and E[d_i, ci] == 0:
                        X0_list.append(np.append(phys_feats[d_i, ci], logit_C[ci]))
                        a1_list.append(nearest_a[d_i, ci])
                        pd_list.append(phi_D[d_i, ci])
                        pw_list.append(phi_W[d_i, ci])
                        y_list.append(Y[d_i, ci])
                        day_list.append(d_i)
            return (
                np.array(X0_list), np.array(a1_list)[:, None],
                np.array(pd_list)[:, None], np.array(pw_list)[:, None],
                np.array(y_list, dtype=int), np.array(day_list, dtype=int)
            )

        X0_tr, a1_tr, pd_tr, pw_tr, y_tr, _ = gather(0, train_end_idx)
        X0_ev, a1_ev, pd_ev, pw_ev, y_ev, days_ev = gather(eval_start_idx, eval_end_idx)

        # Standardize using training mean/std ONLY
        def std_fit_apply(A_tr, A_ev):
            mu = A_tr.mean(axis=0)
            sd = A_tr.std(axis=0) + 1e-6
            return (A_tr - mu) / sd, (A_ev - mu) / sd

        X0_tr_s, X0_ev_s = std_fit_apply(X0_tr, X0_ev)
        a1_tr_s, a1_ev_s = std_fit_apply(a1_tr, a1_ev)
        pd_tr_s, pd_ev_s = std_fit_apply(pd_tr, pd_ev)
        pw_tr_s, pw_ev_s = std_fit_apply(pw_tr, pw_ev)

        prev_tr = float(y_tr.mean())
        preds = {"M-1": np.full(len(y_ev), prev_tr)}

        for m_name, Xtr_m, Xev_m in [
            ("M0",  X0_tr_s, X0_ev_s),
            ("M1",  np.hstack([X0_tr_s, a1_tr_s]), np.hstack([X0_ev_s, a1_ev_s])),
            ("M2a", np.hstack([X0_tr_s, pd_tr_s]), np.hstack([X0_ev_s, pd_ev_s])),
            ("M2b", np.hstack([X0_tr_s, pw_tr_s]), np.hstack([X0_ev_s, pw_ev_s])),
        ]:
            beta = fit_logistic_l2(Xtr_m, y_tr, l2=l2)
            preds[m_name] = predict_logistic(Xev_m, beta)

        return preds, y_ev, days_ev

    # Build main experiment targets (Delta=24h, tau_excl=24h, r_excl=10km)
    print("Building main targets (Delta=24h, tau_excl=24h, r_excl=10km)...")
    Y_main, E_main = build_targets_and_exclusion(24, 24, 10.0)
    print(f"Total cell-days: {Y_main.size}, Active (E=0): {int(np.sum(E_main==0))}, Positive (E=0 & Y=1): {int(np.sum((E_main==0)&(Y_main==1)))}")

    # Chronological folds (0-indexed days from 2024-01-01):
    # Fold A: Train [0..45) Jan1-Feb14 -> Eval [45..60) Feb15-Feb29
    # Fold B: Train [0..60) Jan1-Feb29 -> Eval [60..75) Mar1-Mar15
    # Fold C: Train [0..75) Jan1-Mar15 -> Eval [75..91) Mar16-Mar31
    # Final Locked Test: Train [0..91) Jan1-Mar31 -> Eval [91..121) Apr1-Apr30
    DEV_FOLDS = [("Fold A", 45, 45, 60), ("Fold B", 60, 60, 75), ("Fold C", 75, 75, 91)]

    # Step A: Dev-only Parameter Selection (ell in {25, 50, 100}, kappa in {0.5, 1.0, 2.0})
    print("\n--- Dev-Only Parameter Selection (NEVER touching Final Locked Test!) ---")
    best_cfg = None
    best_dev_bs = 1e9
    dev_grid_log = []
    for ell in (25.0, 50.0, 100.0):
        for kappa in (0.5, 1.0, 2.0):
            na, pd_f, pw_f, cov = compute_network_features(ell=ell, kappa=kappa, r_max=150.0)
            all_p2b, all_y = [], []
            for _, tr_e, ev_s, ev_e in DEV_FOLDS:
                pr, ye, _ = run_fold(tr_e, ev_s, ev_e, Y_main, E_main, na, pd_f, pw_f, cov, l2=10.0)
                all_p2b.append(pr["M2b"])
                all_y.append(ye)
            bs_dev = brier_score(np.concatenate(all_p2b), np.concatenate(all_y))
            dev_grid_log.append({"ell": ell, "kappa": kappa, "dev_bs_M2b": round(bs_dev, 5)})
            print(f"  ell={ell:5.1f} km, kappa={kappa:3.1f} -> Dev Pooled BS(M2b) = {bs_dev:.5f}")
            if bs_dev < best_dev_bs:
                best_dev_bs = bs_dev
                best_cfg = (ell, kappa)

    locked_ell, locked_kappa = best_cfg
    print(f"LOCKED PARAMETERS FROM DEV ONLY: ell={locked_ell} km, kappa={locked_kappa}, R_max=150 km, lambda=10.0")

    # Step B: Run Dev Folds A, B, C + Dev Pooled + Final Locked Test with LOCKED parameters
    na, pd_f, pw_f, cov = compute_network_features(ell=locked_ell, kappa=locked_kappa, r_max=150.0)

    def summarize_eval(preds, y_ev, days_ev):
        out = {
            "n": int(len(y_ev)),
            "positives": int(np.sum(y_ev == 1)),
            "prevalence": round(float(np.mean(y_ev)), 4),
            "models": {}
        }
        bs_m0 = brier_score(preds["M0"], y_ev)
        for m in ("M-1", "M0", "M1", "M2a", "M2b"):
            bs = brier_score(preds[m], y_ev)
            ap, _ = pr_auc_and_curve(preds[m], y_ev)
            out["models"][m] = {
                "bs": round(bs, 5),
                "prAuc": round(ap, 4),
                "rocAuc": round(roc_auc(preds[m], y_ev), 4),
                "logLoss": round(log_loss(preds[m], y_ev), 4),
                "deltaBS_vs_M0": round(bs - bs_m0, 5),
            }
        out["bootstrap_2b_vs_0"] = paired_day_block_bootstrap(preds["M2b"], preds["M0"], y_ev, days_ev, n_rep=500, seed=2027)
        out["bootstrap_2a_vs_0"] = paired_day_block_bootstrap(preds["M2a"], preds["M0"], y_ev, days_ev, n_rep=500, seed=2027)
        out["bootstrap_1_vs_0"] = paired_day_block_bootstrap(preds["M1"], preds["M0"], y_ev, days_ev, n_rep=500, seed=2027)
        return out

    fold_results = {}
    dev_pooled_p = {m: [] for m in ("M-1", "M0", "M1", "M2a", "M2b")}
    dev_pooled_y, dev_pooled_d = [], []

    for fname, tr_e, ev_s, ev_e in DEV_FOLDS:
        pr, ye, de = run_fold(tr_e, ev_s, ev_e, Y_main, E_main, na, pd_f, pw_f, cov, l2=10.0)
        fold_results[fname] = summarize_eval(pr, ye, de)
        for m in dev_pooled_p:
            dev_pooled_p[m].append(pr[m])
        dev_pooled_y.append(ye)
        dev_pooled_d.append(de)

    dev_p_cat = {m: np.concatenate(dev_pooled_p[m]) for m in dev_pooled_p}
    dev_y_cat = np.concatenate(dev_pooled_y)
    dev_d_cat = np.concatenate(dev_pooled_d)
    fold_results["Dev Pooled"] = summarize_eval(dev_p_cat, dev_y_cat, dev_d_cat)

    # FINAL LOCKED TEST (OPENED ONCE!)
    pr_test, y_test, d_test = run_fold(91, 91, 121, Y_main, E_main, na, pd_f, pw_f, cov, l2=10.0)
    fold_results["Final Locked Test"] = summarize_eval(pr_test, y_test, d_test)

    # Also save curves & calibration for Final Locked Test (for Web App!)
    _, pr_curve_m0 = pr_auc_and_curve(pr_test["M0"], y_test)
    _, pr_curve_m2b = pr_auc_and_curve(pr_test["M2b"], y_test)
    calib_m0 = calibration_bins(pr_test["M0"], y_test, n_bins=8)
    calib_m2b = calibration_bins(pr_test["M2b"], y_test, n_bins=8)

    # Step C: Sensitivity Analysis on Final Locked Test
    print("\n--- Sensitivity Analysis (Lead-Time, Exclusion Strictness, Upwind vs Downwind) ---")
    lead_time_sens = []
    for dh in (6, 12, 24, 48):
        Yd, Ed = build_targets_and_exclusion(dh, 24, 10.0)
        prt, yt, dt = run_fold(91, 91, 121, Yd, Ed, na, pd_f, pw_f, cov, l2=10.0)
        ap0, _ = pr_auc_and_curve(prt["M0"], yt)
        ap2b, _ = pr_auc_and_curve(prt["M2b"], yt)
        bs0 = brier_score(prt["M0"], yt)
        bs2b = brier_score(prt["M2b"], yt)
        lead_time_sens.append({
            "horizon": f"{dh}h" + (" (Main)" if dh == 24 else ""),
            "deltaHours": dh,
            "n": int(len(yt)),
            "prevalence": round(float(np.mean(yt)), 4),
            "bs_M0": round(bs0, 5),
            "bs_M2b": round(bs2b, 5),
            "prAuc_M0": round(ap0, 4),
            "prAuc_M2b": round(ap2b, 4),
        })

    excl_sens = []
    for tau_e, r_e in [(0, 0.0), (12, 0.0), (24, 10.0), (48, 20.0)]:
        Ye, Ee = build_targets_and_exclusion(24, tau_e, r_e)
        prt, yt, dt = run_fold(91, 91, 121, Ye, Ee, na, pd_f, pw_f, cov, l2=10.0)
        ap0, _ = pr_auc_and_curve(prt["M0"], yt)
        ap2b, _ = pr_auc_and_curve(prt["M2b"], yt)
        excl_sens.append({
            "label": f"tau={tau_e}h, r={int(r_e)}km",
            "n": int(len(yt)),
            "prevalence": round(float(np.mean(yt)), 4),
            "bs_M0": round(brier_score(prt["M0"], yt), 5),
            "bs_M2b": round(brier_score(prt["M2b"], yt), 5),
            "prAuc_M0": round(ap0, 4),
            "prAuc_M2b": round(ap2b, 4),
        })

    # Wind direction physics check: Downwind vs Distance-only (kappa=0) vs Upwind (psi + pi)
    _, _, pw_up, _ = compute_network_features(ell=locked_ell, kappa=locked_kappa, r_max=150.0, wind_shift=math.pi)
    pr_up, y_up, _ = run_fold(91, 91, 121, Y_main, E_main, na, pd_f, pw_up, cov, l2=10.0)
    ap_up, _ = pr_auc_and_curve(pr_up["M2b"], y_up)
    wind_sens = {
        "downwind_M2b": fold_results["Final Locked Test"]["models"]["M2b"],
        "distance_only_M2a": fold_results["Final Locked Test"]["models"]["M2a"],
        "upwind_check": {
            "bs": round(brier_score(pr_up["M2b"], y_up), 5),
            "prAuc": round(ap_up, 4),
            "rocAuc": round(roc_auc(pr_up["M2b"], y_up), 4),
        },
    }

    results = {
        "metadata": {
            "domain": "Northern Thailand (17.8N-20.2N, 97.8E-100.6E, 56 cells, 0.4 deg)",
            "period": "2024-01-01 to 2024-04-30 (121 days, 06:00 ICT)",
            "stations": len(STATIONS),
            "covered_cells": int(np.sum(cov)),
            "viirs_2023_hotspots": len(firms_2023),
            "viirs_2024_hotspots": len(firms_2024),
            "locked_params": {"ell_km": locked_ell, "kappa": locked_kappa, "r_max_km": 150.0, "l2_lambda": 10.0, "pm25_window_days": 30, "tau_excl_h": 24, "r_excl_km": 10.0},
        },
        "dev_param_grid": dev_grid_log,
        "folds": fold_results,
        "final_test_curves": {
            "calibM0": calib_m0,
            "calibM2b": calib_m2b,
            "prCurveM0": pr_curve_m0,
            "prCurveM2b": pr_curve_m2b,
        },
        "sensitivity": {
            "lead_time": lead_time_sens,
            "exclusion": excl_sens,
            "wind_direction": wind_sens,
        },
    }

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    print("\n================ REAL EXPERIMENT SUMMARY ================")
    for fk in ("Fold A", "Fold B", "Fold C", "Dev Pooled", "Final Locked Test"):
        r = fold_results[fk]
        m0, m1, m2a, m2b = r["models"]["M0"], r["models"]["M1"], r["models"]["M2a"], r["models"]["M2b"]
        b2b = r["bootstrap_2b_vs_0"]
        print(f"{fk:18s} | N={r['n']:4d} prev={r['prevalence']:.4f} | "
              f"BS: M0={m0['bs']:.5f} M1={m1['bs']:.5f} M2a={m2a['bs']:.5f} M2b={m2b['bs']:.5f} | "
              f"PR: M0={m0['prAuc']:.4f} M2b={m2b['prAuc']:.4f} | "
              f"dBS 95%CI=[{b2b['deltaBS']['ciLow']:+.5f},{b2b['deltaBS']['ciHigh']:+.5f}]")
    print("\nLead-Time Sensitivity (Final Locked Test):")
    for lt in lead_time_sens:
        print(f"  {lt['horizon']:12s} | N={lt['n']} prev={lt['prevalence']:.4f} | BS: M0={lt['bs_M0']:.5f} M2b={lt['bs_M2b']:.5f} | PR: M0={lt['prAuc_M0']:.4f} M2b={lt['prAuc_M2b']:.4f}")
    print("\nExclusion Sensitivity (Final Locked Test):")
    for ex in excl_sens:
        print(f"  {ex['label']:18s} | N={ex['n']} prev={ex['prevalence']:.4f} | BS: M0={ex['bs_M0']:.5f} M2b={ex['bs_M2b']:.5f} | PR: M0={ex['prAuc_M0']:.4f} M2b={ex['prAuc_M2b']:.4f}")
    print("\nWind Direction Physics Check (Final Locked Test):")
    print(" ", json.dumps(wind_sens))
    print(f"\nSaved full real results -> {OUT_JSON}")


if __name__ == "__main__":
    main()
