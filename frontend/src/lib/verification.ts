import type { Dataset, Story, Visual, VisualStats } from '../types/story';
import { formatFixed } from './format';
import { gini, historicalPercentile, pearson, periodReturn } from './recompute';

/**
 * Decide whether a visual carries a client-RECOMPUTABLE Pearson r with explicit dataset linkage
 * — the CORRELATION case. Lives here (not in the component) so `resolveVerification` can use it
 * without a component→lib→component import cycle; `TamperStudio` re-exports it for the
 * correlation-only page furniture (RealIncident / FindTheLimit) that mount on this same seam.
 */
export function pickTamperDataset(
  stats: VisualStats | undefined,
  datasets: Dataset[],
): Dataset | null {
  if (!stats) return null;
  if (typeof stats.pearson_r !== 'number') return null;
  if (!stats.source_dataset_id) return null;
  if (!Array.isArray(stats.value_columns) || stats.value_columns.length !== 2) return null;
  const ds = datasets.find((d) => d.id === stats.source_dataset_id);
  if (!ds || !Array.isArray(ds.rows) || ds.rows.length < 3) return null;
  const cols = new Set(ds.columns.map((c) => c.name));
  if (!stats.value_columns.every((c) => cols.has(c))) return null;
  return ds;
}

/**
 * DEVICE-AWARE verification resolver — the single seam deciding whether a visual carries a
 * CHEAP, client-recomputable, dataset-linked statistic, and (if so) returning everything the
 * interactive layer needs to recompute it live in the browser: the row source, a closure that
 * recomputes the headline value from the UNCHANGED shipped rows, the claimed value, per-device
 * formatting + slider range, and a "show your work" descriptor for the recompute proof.
 *
 * SCOPE — the four CHEAP devices the gate recomputes from explicit linkage:
 *   - correlation           (pearson_r          + value_columns)
 *   - concentration         (concentration.gini + value_column)
 *   - historical_percentile (historical_percentile.percentile_rank + move_field)
 *   - period_return         (period_return.total_return + price_field/period_field)
 *
 * OUT OF SCOPE (returns null): regression / decomposition / eta² / bootstrap / leave-one-out.
 * Those are HEAVY (a TS port would invite divergence; integrity.py itself refuses to reimplement
 * them) and are handled by a later baked-replay commit.
 *
 * LOAD-BEARING CORRECTNESS PROPERTY: `recompute` always re-reads the FIXED dataset rows; it never
 * sees a value the visitor moved. The visitor tampers only the *claimed* number — recompute is
 * the immutable ground truth it is judged against. Every per-device tolerance mirrors the gate's
 * (`core/integrity.py`) so a browser verdict matches what the gate certifies.
 */

export type VerificationDevice =
  | 'correlation'
  | 'concentration'
  | 'historical_percentile'
  | 'period_return';

/** The tolerances the gate (`core/integrity.py`) uses, mirrored byte-for-byte. */
export const PEARSON_TOLERANCE = 0.02;
export const CONCENTRATION_TOLERANCE = 0.01;
export const HISTORICAL_PERCENTILE_TOLERANCE = 0.01;
export const PERIOD_RETURN_TOLERANCE = 0.02; // RELATIVE: tol = T · max(1, |claimed|)

/** A column listed in the recompute-proof "show your work" row table. */
export interface ProofColumn {
  /** The dataset column name read for this device. */
  field: string;
  /** Short role label, e.g. "value", "x", "period". */
  role: string;
}

/** Everything the recompute-proof needs to render the device's "show your work" panel. */
export interface VerificationProof {
  /** The device's formula, shown verbatim (e.g. "G = (2·Σ i·xᵢ)/(n·Σx) − (n+1)/n"). */
  formula: string;
  /** The columns the device reads, in display order. */
  columns: ProofColumn[];
}

/**
 * A resolved, device-generic verification descriptor. Drives both the tamper studio (slider +
 * verdict) and the recompute proof — neither hard-codes a device any longer.
 */
export interface VerificationDescriptor {
  device: VerificationDevice;
  /** The dataset whose shipped rows are the immutable ground truth. */
  dataset: Dataset;
  /** Recompute the headline value from the FIXED rows. Null when degenerate ("nothing to certify"). */
  recompute: () => number | null;
  /** The claimed headline value the visitor tampers. */
  claimed: number;
  /** Short label for the headline statistic, e.g. "r", "Gini", "percentile", "return". */
  valueLabel: string;
  /** Format the headline value for display (signed where it reads as a coefficient). */
  format: (n: number) => string;
  /** Slider bounds + step for the claimed value (per device: r∈[−1,1]; gini/pct∈[0,1]; return wide). */
  sliderRange: { min: number; max: number; step: number };
  /** Absolute tolerance for |claimed − recomputed|. For period_return this is the BASE of a relative band. */
  tolerance: number;
  /** True for period_return: the band is `tolerance · max(1, |claimed|)`, not absolute. */
  relativeTolerance: boolean;
  /** "Show your work" descriptor for the recompute proof. */
  proof: VerificationProof;
}

/** Signed value to 2dp, e.g. "+0.42" / "−0.54" — a coefficient convention. */
const fmtSigned = (n: number): string => formatFixed(n, 2, true);
/** A 0–1 share as a percent integer above 1%, decimal below, never a misleading "0%". */
function fmtSharePct(fraction: number): string {
  const pct = fraction * 100;
  if (pct >= 1) return `${Math.round(pct)}%`;
  if (pct >= 0.05) return `${pct.toFixed(1)}%`;
  return pct <= 0 ? '0%' : '<0.1%';
}
/** A fractional return as a signed percent, e.g. "+21%" / "−8%". */
const fmtReturn = (n: number): string => {
  const pct = n * 100;
  const sign = pct >= 0 ? '+' : '−';
  return `${sign}${Math.abs(pct) >= 1 ? Math.round(Math.abs(pct)) : Math.abs(pct).toFixed(1)}%`;
};

/** Pull a declared column from a dataset's columns. */
const hasColumn = (ds: Dataset, name: string): boolean =>
  Array.isArray(ds.columns) && ds.columns.some((c) => c.name === name);

const datasetById = (datasets: Dataset[], id: string | undefined): Dataset | undefined =>
  id ? datasets.find((d) => d.id === id) : undefined;

/**
 * Resolve a visual's stats to a device-generic verification descriptor, or null when the visual
 * carries no CHEAP recomputable, dataset-linked device. Correlation routes through the existing
 * `pickTamperDataset` so its behaviour is byte-identical to before.
 */
export function resolveVerification(
  stats: VisualStats | undefined,
  datasets: Dataset[],
): VerificationDescriptor | null {
  if (!stats) return null;

  // ── correlation (unchanged: same seam the tamper studio always mounted on) ──
  const corrDs = pickTamperDataset(stats, datasets);
  if (corrDs) {
    const [xField, yField] = stats.value_columns as [string, string];
    return {
      device: 'correlation',
      dataset: corrDs,
      claimed: stats.pearson_r as number,
      recompute: () => {
        const xs: number[] = [];
        const ys: number[] = [];
        for (const row of corrDs.rows) {
          const x = row[xField];
          const y = row[yField];
          if (typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y)) {
            xs.push(x);
            ys.push(y);
          }
        }
        return pearson(xs, ys);
      },
      valueLabel: 'r',
      format: fmtSigned,
      sliderRange: { min: -1, max: 1, step: 0.01 },
      tolerance: PEARSON_TOLERANCE,
      relativeTolerance: false,
      proof: {
        formula: 'r = cov(x, y) / (sₓ · s_y)',
        columns: [
          { field: xField, role: 'x' },
          { field: yField, role: 'y' },
        ],
      },
    };
  }

  // ── concentration (gini; top-k share is shown but the headline tampered is gini) ──
  const conc = stats.concentration;
  if ((stats.relationship === 'concentration' || conc) && conc && typeof conc.gini === 'number') {
    const ds = datasetById(datasets, stats.source_dataset_id);
    if (ds && Array.isArray(ds.rows) && ds.rows.length >= 2 && hasColumn(ds, conc.value_column)) {
      return {
        device: 'concentration',
        dataset: ds,
        claimed: conc.gini,
        recompute: () => gini(cleanColumn(ds, conc.value_column)),
        valueLabel: 'Gini',
        format: (n) => n.toFixed(2),
        sliderRange: { min: 0, max: 1, step: 0.01 },
        tolerance: CONCENTRATION_TOLERANCE,
        relativeTolerance: false,
        proof: {
          formula: 'G = (2·Σ i·x₍ᵢ₎) / (n·Σx) − (n+1)/n   (xᵢ sorted ascending)',
          columns: [{ field: conc.value_column, role: 'value' }],
        },
      };
    }
  }

  // ── historical_percentile (rank of the claimed observed within its own history) ──
  const hp = stats.historical_percentile;
  if (
    (stats.relationship === 'historical_percentile' || hp) &&
    hp &&
    typeof hp.percentile_rank === 'number' &&
    typeof hp.observed === 'number'
  ) {
    const ds = datasetById(datasets, stats.source_dataset_id);
    if (ds && Array.isArray(ds.rows) && ds.rows.length >= 2 && hasColumn(ds, hp.move_field)) {
      return {
        device: 'historical_percentile',
        dataset: ds,
        claimed: hp.percentile_rank,
        recompute: () => {
          const rec = historicalPercentile(ds.rows, hp.move_field, hp.observed);
          return rec ? rec.percentile_rank : null;
        },
        valueLabel: 'percentile',
        format: fmtSharePct,
        sliderRange: { min: 0, max: 1, step: 0.01 },
        tolerance: HISTORICAL_PERCENTILE_TOLERANCE,
        relativeTolerance: false,
        proof: {
          formula: 'rank = (#{v < observed} + 0.5·#{v = observed}) / N',
          columns: [{ field: hp.move_field, role: 'value' }],
        },
      };
    }
  }

  // ── period_return (total return over the window) ──
  const pr = stats.period_return;
  if (
    (stats.relationship === 'period_return' || pr) &&
    pr &&
    typeof pr.total_return === 'number'
  ) {
    const ds = datasetById(datasets, stats.source_dataset_id);
    if (
      ds &&
      Array.isArray(ds.rows) &&
      ds.rows.length >= 2 &&
      hasColumn(ds, pr.price_field) &&
      hasColumn(ds, pr.period_field)
    ) {
      return {
        device: 'period_return',
        dataset: ds,
        claimed: pr.total_return,
        recompute: () => {
          const rec = periodReturn(ds.rows, pr.price_field, pr.period_field);
          return rec ? rec.total_return : null;
        },
        valueLabel: 'return',
        format: fmtReturn,
        // Returns can exceed 1 (a 2× rise = +1.0); give the slider headroom both ways.
        sliderRange: { min: -1, max: 3, step: 0.01 },
        tolerance: PERIOD_RETURN_TOLERANCE,
        relativeTolerance: true,
        proof: {
          formula: 'total = p_last / p_first − 1   (periods sorted ascending)',
          columns: [
            { field: pr.period_field, role: 'period' },
            { field: pr.price_field, role: 'price' },
          ],
        },
      };
    }
  }

  return null;
}

/** Clean numeric column extraction (drop-missing), mirroring the gate's intake. */
function cleanColumn(ds: Dataset, field: string): number[] {
  const out: number[] = [];
  for (const row of ds.rows) {
    const v = row[field];
    if (typeof v === 'number' && Number.isFinite(v)) out.push(v);
    else if (typeof v === 'string' && v.trim() && Number.isFinite(Number(v))) out.push(Number(v));
  }
  return out;
}

/** True iff the claim reproduces the recomputed value within the descriptor's (possibly relative) band. */
export function descriptorCertifies(desc: VerificationDescriptor, claimed: number): boolean {
  const rec = desc.recompute();
  if (rec === null) return false;
  const band = desc.relativeTolerance
    ? desc.tolerance * Math.max(1, Math.abs(claimed))
    : desc.tolerance;
  return Math.abs(claimed - rec) <= band;
}

/**
 * The single extension point for "what is verifiable". A visual qualifies when it resolves to a
 * supported CHEAP device via `resolveVerification`. The toggle's self-gating
 * (`available = storyVerifiableVisuals(story).length > 0`) follows automatically.
 */
export function storyVerifiableVisuals(story: Story): Visual[] {
  return story.visuals.filter((v) => resolveVerification(v.stats, story.datasets) !== null);
}
