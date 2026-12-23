/**
 * PM2.5 Network Mathematical Model Engine (YSC 2027)
 * Rigorous Mathematical & Statistical Formulation (Judge-Revised Edition)
 */

const MathEngine = (function() {
  const EPSILON_Z = 1e-3;    // ug/m^3 guard for MAD = 0
  const EPSILON_PHI = 1e-6;  // dimensionless guard for network weight sum
  const EARTH_RADIUS_KM = 6371.0;

  /**
   * Deterministic seeded PRNG (Mulberry32) for reproducible bootstrap intervals
   */
  function mulberry32(seed) {
    let a = seed >>> 0;
    return function() {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /**
   * Calculate Median of numeric array
   */
  function median(arr) {
    if (!arr || arr.length === 0) return 0;
    const sorted = [...arr].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 !== 0 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  }

  /**
   * Calculate Median Absolute Deviation (MAD)
   */
  function mad(arr, med) {
    if (!arr || arr.length === 0) return 0;
    const m = med !== undefined ? med : median(arr);
    const absDevs = arr.map(x => Math.abs(x - m));
    return median(absDevs);
  }

  /**
   * Station PM2.5 Standardized Anomaly z_j(t) and Positive Anomaly a_j(t)
   * z_j(t) = (p_j(t) - med_j(t)) / (1.4826 * MAD_j(t) + eps_z), a_j(t) = max(0, z_j(t))
   */
  function calculateStationAnomaly(currentValue, pastWindow) {
    const med = median(pastWindow);
    const m = mad(pastWindow, med);
    const denom = 1.4826 * m + EPSILON_Z;
    const z = (currentValue - med) / denom;
    const a = Math.max(0, z);
    return {
      currentValue,
      median: med,
      mad: m,
      z: parseFloat(z.toFixed(4)),
      a: parseFloat(a.toFixed(4))
    };
  }

  /**
   * Haversine Distance (km)
   */
  function haversineDistance(lat1, lon1, lat2, lon2) {
    const toRad = deg => (deg * Math.PI) / 180;
    const dLat = toRad(lat2 - lat1);
    const dLon = toRad(lon2 - lon1);
    const phi1 = toRad(lat1);
    const phi2 = toRad(lat2);

    const a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
              Math.cos(phi1) * Math.cos(phi2) *
              Math.sin(dLon / 2) * Math.sin(dLon / 2);
    const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    return EARTH_RADIUS_KM * c;
  }

  /**
   * Azimuth Bearing Angle theta_ij (radians, 0 to 2*PI, clockwise from North)
   */
  function bearingAngle(lat1, lon1, lat2, lon2) {
    const toRad = deg => (deg * Math.PI) / 180;
    const phi1 = toRad(lat1);
    const phi2 = toRad(lat2);
    const dLon = toRad(lon2 - lon1);

    const y = Math.sin(dLon) * Math.cos(phi2);
    const x = Math.cos(phi1) * Math.sin(phi2) - Math.sin(phi1) * Math.cos(phi2) * Math.cos(dLon);
    let brng = Math.atan2(y, x);
    if (brng < 0) brng += 2 * Math.PI;
    return brng;
  }

  /**
   * Wind-To Vector Direction psi_i(t) = atan2(u10, v10) mod 2*PI
   */
  function windToDirection(u10, v10) {
    let psi = Math.atan2(u10, v10);
    if (psi < 0) psi += 2 * Math.PI;
    return psi;
  }

  /**
   * Distance Weight D_ij = exp(-d_ij / ell)
   */
  function distanceWeight(d_ij, ell = 50.0) {
    return Math.exp(-d_ij / Math.max(ell, 1.0));
  }

  /**
   * Wind Alignment Weight W_ij(t) = exp(kappa * [cos(theta_ij - psi_i(t)) - 1])
   */
  function windAlignmentWeight(theta_ij, psi_i, kappa = 1.0) {
    if (kappa <= 0) return 1.0;
    const diff = theta_ij - psi_i;
    return Math.exp(kappa * (Math.cos(diff) - 1.0));
  }

  /**
   * Compute Distance-Only Network Score Phi_i^(D)(t) and Distance+Wind Network Score Phi_i(t)
   * over valid station set S_i(t; R_max) = { j : d_ij <= R_max }
   */
  function computeNetworkScoresForCell(cell, stations, params = {}) {
    const ell = params.ell || 50.0;
    const kappa = params.kappa !== undefined ? params.kappa : 1.0;
    const rMax = params.rMax || 150.0;

    let sumDistWeights = 0;
    let sumDistScore = 0;
    let sumTotalWeights = 0;
    let sumTotalScore = 0;

    let validStationCount = 0;
    let minDistance = Infinity;
    let nearestStation = null;
    const stationInfluences = [];

    stations.forEach(st => {
      const d_ij = haversineDistance(cell.lat, cell.lon, st.lat, st.lon);
      if (d_ij <= rMax && d_ij < minDistance) {
        minDistance = d_ij;
        nearestStation = st;
      }

      if (d_ij <= rMax) {
        validStationCount++;
        const theta_ij = bearingAngle(cell.lat, cell.lon, st.lat, st.lon);
        const D_ij = distanceWeight(d_ij, ell);
        const W_ij = windAlignmentWeight(theta_ij, cell.windToRad, kappa);
        const q_ij = D_ij * W_ij;

        sumDistWeights += D_ij;
        sumDistScore += D_ij * st.a;

        sumTotalWeights += q_ij;
        sumTotalScore += q_ij * st.a;

        stationInfluences.push({
          name: st.name,
          distance: d_ij,
          bearingRad: theta_ij,
          bearingDeg: (theta_ij * 180) / Math.PI,
          D_ij,
          W_ij,
          q_ij,
          a: st.a
        });
      }
    });

    const phi_D = sumDistWeights > 0 ? sumDistScore / (sumDistWeights + EPSILON_PHI) : 0;
    const phi_W = sumTotalWeights > 0 ? sumTotalScore / (sumTotalWeights + EPSILON_PHI) : 0;

    return {
      phi_D: parseFloat(phi_D.toFixed(4)),
      phi_W: parseFloat(phi_W.toFixed(4)),
      nearestStationName: nearestStation ? nearestStation.name : 'None in R_max',
      nearestDistance: nearestStation ? parseFloat(minDistance.toFixed(2)) : null,
      nearestA: nearestStation ? nearestStation.a : 0,
      validStationCount,
      isCovered: validStationCount > 0 && sumTotalWeights > 0.01,
      stationInfluences: stationInfluences.sort((a, b) => b.q_ij - a.q_ij)
    };
  }

  /**
   * Harmonic Seasonality S1(d), S2(d) with leap-year 365.25 denominator
   */
  function harmonicSeasonality(dayOfYear) {
    const angle = (2 * Math.PI * dayOfYear) / 365.25;
    return {
      S1: Math.sin(angle),
      S2: Math.cos(angle)
    };
  }

  /**
   * Jeffreys-Smoothed Historical Hotspot Rate C_i = (n_i^hot + 0.5) / (n_i + 1)
   * and log-odds transform logit(C_i) = ln(C_i / (1 - C_i))
   */
  function historicalTendency(n_hot, n_total) {
    return (n_hot + 0.5) / (n_total + 1.0);
  }

  function logit(p) {
    const clipped = Math.min(1 - 1e-6, Math.max(1e-6, p));
    return Math.log(clipped / (1.0 - clipped));
  }

  /**
   * Sigmoid / Logistic Function: pi = 1 / (1 + exp(-eta))
   */
  function sigmoid(eta) {
    if (eta > 35) return 1.0;
    if (eta < -35) return 0.0;
    return 1.0 / (1.0 + Math.exp(-eta));
  }

  /**
   * L2-Regularized Logistic GLM Inference for the 5 Stepwise Hierarchy Models:
   * M-1: Constant-Prevalence Benchmark
   * M0:  Physical Baseline (Weather + DEM + sin/cos Aspect + NDVI + Seasonality + logit(C_i))
   * M1:  M0 + Nearest-Station Anomaly (a_nearest)
   * M2a: M0 + Distance-only Network Precursor (Phi_D)
   * M2b: M0 + Distance + Wind Network Precursor (Phi_W)
   */
  function evaluateModelHierarchy(cell, scores, prevalence = 0.082) {
    const tempZ = (cell.temp2m - 28.0) / 4.5;
    const rhZ = (45.0 - cell.rh) / 12.0;
    const windSpdZ = (cell.windSpeed - 3.2) / 1.8;
    const rainZ = (0.5 - cell.rain24h) / 2.0;
    const soilMoistZ = (0.18 - cell.soilMoisture) / 0.08;
    const elevZ = (cell.elevation - 600.0) / 350.0;
    const slopeZ = (cell.slope - 15.0) / 8.0;
    const aspectRad = ((cell.aspect || 0) * Math.PI) / 180.0;
    const sinAspect = Math.sin(aspectRad);
    const cosAspect = Math.cos(aspectRad);
    const ndviZ = (0.45 - cell.ndvi) / 0.15;
    const seasonS1 = cell.seasonS1 !== undefined ? cell.seasonS1 : 0.3;
    const seasonS2 = cell.seasonS2 !== undefined ? cell.seasonS2 : -0.8;
    const logitC = logit(cell.C_i);
    const logitCZ = (logitC - (-2.45)) / 0.85;

    const beta_0 = -2.65;
    const eta_M0 = beta_0 +
      (0.36 * tempZ) +
      (0.40 * rhZ) +
      (0.22 * windSpdZ) +
      (0.30 * rainZ) +
      (0.26 * soilMoistZ) +
      (0.16 * elevZ) +
      (0.20 * slopeZ) +
      (0.08 * sinAspect) +
      (-0.06 * cosAspect) +
      (0.32 * ndviZ) +
      (0.14 * seasonS1) +
      (0.18 * seasonS2) +
      (0.68 * logitCZ);

    const pi_M_neg1 = prevalence;
    const pi_M0 = sigmoid(eta_M0);

    const eta_M1 = eta_M0 + (0.48 * scores.nearestA);
    const pi_M1 = sigmoid(eta_M1);

    const eta_M2a = eta_M0 + (0.76 * scores.phi_D);
    const pi_M2a = sigmoid(eta_M2a);

    const eta_M2b = eta_M0 + (1.05 * scores.phi_W);
    const pi_M2b = sigmoid(eta_M2b);

    return {
      'M-1': parseFloat(pi_M_neg1.toFixed(4)),
      'M0': parseFloat(pi_M0.toFixed(4)),
      'M1': parseFloat(pi_M1.toFixed(4)),
      'M2a': parseFloat(pi_M2a.toFixed(4)),
      'M2b': parseFloat(pi_M2b.toFixed(4)),
      eta_M_neg1: parseFloat(logit(prevalence).toFixed(3)),
      eta_M0: parseFloat(eta_M0.toFixed(3)),
      eta_M1: parseFloat(eta_M1.toFixed(3)),
      eta_M2a: parseFloat(eta_M2a.toFixed(3)),
      eta_M2b: parseFloat(eta_M2b.toFixed(3)),
      logitC: parseFloat(logitC.toFixed(3)),
      sinAspect: parseFloat(sinAspect.toFixed(2)),
      cosAspect: parseFloat(cosAspect.toFixed(2))
    };
  }

  /**
   * Spatiotemporal Exclusion Evaluator E_i(t; tau_excl, r_excl)
   */
  function evaluateExclusion(cell, pastHotspots, tauExclHours = 24, rExclKm = 10) {
    if (rExclKm <= 0) return 0;
    for (let i = 0; i < pastHotspots.length; i++) {
      const h = pastHotspots[i];
      if (h.hoursAgo <= tauExclHours) {
        const d = haversineDistance(cell.lat, cell.lon, h.lat, h.lon);
        if (d <= rExclKm) return 1;
      }
    }
    return 0;
  }

  /**
   * Brier Score: BS = (1 / N) * sum((pi_k - Y_k)^2)
   */
  function calculateBrierScore(predictions, groundTruths) {
    if (!predictions || predictions.length === 0) return 0;
    let sum = 0;
    for (let i = 0; i < predictions.length; i++) {
      const diff = predictions[i] - groundTruths[i];
      sum += diff * diff;
    }
    return parseFloat((sum / predictions.length).toFixed(5));
  }

  /**
   * Binary Cross-Entropy / Log Loss
   */
  function calculateLogLoss(predictions, groundTruths) {
    if (!predictions || predictions.length === 0) return 0;
    let sum = 0;
    for (let i = 0; i < predictions.length; i++) {
      const p = Math.min(1 - 1e-7, Math.max(1e-7, predictions[i]));
      const y = groundTruths[i];
      sum += -(y * Math.log(p) + (1 - y) * Math.log(1 - p));
    }
    return parseFloat((sum / predictions.length).toFixed(4));
  }

  /**
   * ROC-AUC (exact trapezoidal integration with tie handling)
   */
  function calculateROCAUC(predictions, groundTruths) {
    const n = predictions.length;
    if (n === 0) return 0.5;
    const totalPos = groundTruths.reduce((a, b) => a + b, 0);
    const totalNeg = n - totalPos;
    if (totalPos === 0 || totalNeg === 0) return 0.5;

    const paired = predictions.map((p, i) => ({ p, y: groundTruths[i] }))
      .sort((a, b) => b.p - a.p);

    let tp = 0, fp = 0, prevTp = 0, prevFp = 0, area = 0;
    let i = 0;
    while (i < n) {
      let j = i;
      while (j < n && paired[j].p === paired[i].p) {
        if (paired[j].y === 1) tp++;
        else fp++;
        j++;
      }
      area += (fp - prevFp) * (tp + prevTp) / 2.0;
      prevTp = tp;
      prevFp = fp;
      i = j;
    }
    return parseFloat((area / (totalPos * totalNeg)).toFixed(4));
  }

  /**
   * PR-AUC (Average Precision with exact tie handling) and PR curve points
   */
  function calculatePRAUC(predictions, groundTruths) {
    const n = predictions.length;
    if (n === 0) return { prAuc: 0, points: [] };

    const totalPositives = groundTruths.reduce((acc, v) => acc + v, 0);
    if (totalPositives === 0) return { prAuc: 0, points: [] };

    const paired = predictions.map((p, i) => ({ p, y: groundTruths[i] }))
      .sort((a, b) => b.p - a.p);

    let tp = 0, fp = 0, prevRecall = 0, prAuc = 0;
    const curvePoints = [{ recall: 0, precision: 1.0 }];

    let i = 0;
    while (i < n) {
      let j = i;
      while (j < n && paired[j].p === paired[i].p) {
        if (paired[j].y === 1) tp++;
        else fp++;
        j++;
      }
      const recall = tp / totalPositives;
      const precision = tp / (tp + fp);
      if (recall > prevRecall) {
        prAuc += (recall - prevRecall) * precision;
        curvePoints.push({
          recall: parseFloat(recall.toFixed(4)),
          precision: parseFloat(precision.toFixed(4))
        });
        prevRecall = recall;
      }
      i = j;
    }

    return {
      prAuc: parseFloat(prAuc.toFixed(4)),
      points: curvePoints
    };
  }

  /**
   * Probability Calibration (Reliability Diagram Data)
   * Uses adaptive bins (only returns bins with sampleCount > 0 so curves never plunge to 0 on empty bins)
   */
  function calculateCalibration(predictions, groundTruths, numBins = 8) {
    const bins = Array.from({ length: numBins }, () => ({
      sumPred: 0,
      sumTrue: 0,
      count: 0
    }));

    for (let i = 0; i < predictions.length; i++) {
      const p = predictions[i];
      const y = groundTruths[i];
      let bIdx = Math.floor(p * numBins);
      if (bIdx >= numBins) bIdx = numBins - 1;
      bins[bIdx].sumPred += p;
      bins[bIdx].sumTrue += y;
      bins[bIdx].count += 1;
    }

    return bins
      .map((b, idx) => ({
        binIndex: idx,
        binCenter: parseFloat(((idx + 0.5) / numBins).toFixed(2)),
        meanPredicted: b.count > 0 ? parseFloat((b.sumPred / b.count).toFixed(4)) : 0,
        fractionPositives: b.count > 0 ? parseFloat((b.sumTrue / b.count).toFixed(4)) : 0,
        sampleCount: b.count
      }))
      .filter(b => b.sampleCount >= 3);
  }

  /**
   * Paired Time-Block Bootstrap (resamples contiguous day-blocks of grid cells together
   * to preserve both temporal and within-day spatial autocorrelation)
   */
  function pairedBlockBootstrap(predsA, predsB, groundTruths, numReplications = 500, blockSize = 30, seed = 2027) {
    const n = predsA.length;
    const rng = mulberry32(seed);
    const numBlocks = Math.max(1, Math.floor(n / blockSize));
    const deltaBSList = [];
    const deltaPRList = [];

    for (let rep = 0; rep < numReplications; rep++) {
      const samplePredA = [];
      const samplePredB = [];
      const sampleTruth = [];

      for (let b = 0; b < numBlocks; b++) {
        const blk = Math.floor(rng() * numBlocks);
        const start = blk * blockSize;
        const end = Math.min(n, start + blockSize);
        for (let k = start; k < end; k++) {
          samplePredA.push(predsA[k]);
          samplePredB.push(predsB[k]);
          sampleTruth.push(groundTruths[k]);
        }
      }

      const bsA = calculateBrierScore(samplePredA, sampleTruth);
      const bsB = calculateBrierScore(samplePredB, sampleTruth);
      deltaBSList.push(bsA - bsB);

      const prA = calculatePRAUC(samplePredA, sampleTruth).prAuc;
      const prB = calculatePRAUC(samplePredB, sampleTruth).prAuc;
      deltaPRList.push(prA - prB);
    }

    deltaBSList.sort((a, b) => a - b);
    deltaPRList.sort((a, b) => a - b);

    const lowIdx = Math.floor(numReplications * 0.025);
    const highIdx = Math.floor(numReplications * 0.975);
    const nonPosPR = deltaPRList.filter(d => d <= 0).length;
    const pValuePR = Math.max(1 / numReplications, nonPosPR / numReplications);

    return {
      deltaBS: {
        mean: parseFloat((deltaBSList.reduce((a, b) => a + b, 0) / numReplications).toFixed(5)),
        ciLow: parseFloat(deltaBSList[lowIdx].toFixed(5)),
        ciHigh: parseFloat(deltaBSList[highIdx].toFixed(5)),
        distribution: deltaBSList
      },
      deltaPRAUC: {
        mean: parseFloat((deltaPRList.reduce((a, b) => a + b, 0) / numReplications).toFixed(4)),
        ciLow: parseFloat(deltaPRList[lowIdx].toFixed(4)),
        ciHigh: parseFloat(deltaPRList[highIdx].toFixed(4)),
        pValue: parseFloat(pValuePR.toFixed(4)),
        distribution: deltaPRList
      }
    };
  }

  return {
    EPSILON_Z,
    EPSILON_PHI,
    median,
    mad,
    calculateStationAnomaly,
    haversineDistance,
    bearingAngle,
    windToDirection,
    distanceWeight,
    windAlignmentWeight,
    computeNetworkScoresForCell,
    harmonicSeasonality,
    historicalTendency,
    logit,
    sigmoid,
    evaluateModelHierarchy,
    evaluateExclusion,
    calculateBrierScore,
    calculateLogLoss,
    calculateROCAUC,
    calculatePRAUC,
    calculateCalibration,
    pairedBlockBootstrap
  };
})();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = MathEngine;
}
