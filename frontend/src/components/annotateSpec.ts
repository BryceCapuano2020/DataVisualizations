// annotateSpec — compose literal-valued annotation layers on top of an already
// enhanced Vega-Lite spec. Runs in Chart.tsx AFTER enhanceSpec.
//
// The key contract: annotation encodings must land on the SAME x/y field+scale
// as the base chart. enhanceSpec may have already wrapped the chart into a
// layered spec, so we (a) infer the base x/y field+type from the PRE-enhanced
// spec's encoding, and (b) merge our layers whether the enhanced spec is a
// single view or already-layered — by wrapping the base into { layer: [...] }
// and appending the annotation layers on top.
//
// Coordinates are literals: temporal/ordinal x uses the string value, a
// quantitative axis uses the number. We map them onto the base scale by reusing
// the base field name with a `datum` literal so Vega projects them correctly.

import type { VegaLiteSpec, VisualAnnotation } from '../types/story';
import { palette } from './chartTheme';
import { cssBackground } from './enhanceSpec';

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyRec = Record<string, any>;

const FONT_UI = '"Libre Franklin", system-ui, sans-serif';

interface AxisInfo {
  field: string;
  type: string; // 'quantitative' | 'temporal' | 'ordinal' | 'nominal'
  scaleType?: string; // 'log' | 'linear' | ...
}

// Pull the x/y axis field+type out of a spec's encoding. We look at the
// pre-enhanced spec first (its encoding is the source of truth), falling back to
// the first layer of an enhanced/layered spec if needed.
function readAxes(spec: AnyRec): { x: AxisInfo | null; y: AxisInfo | null } {
  const enc: AnyRec | undefined =
    spec?.encoding ??
    (Array.isArray(spec?.layer)
      ? spec.layer.find((l: AnyRec) => l?.encoding?.x || l?.encoding?.y)?.encoding
      : undefined);
  const x =
    enc?.x?.field != null
      ? { field: enc.x.field, type: enc.x.type ?? 'quantitative', scaleType: enc.x.scale?.type }
      : null;
  const y =
    enc?.y?.field != null
      ? { field: enc.y.field, type: enc.y.type ?? 'quantitative', scaleType: enc.y.scale?.type }
      : null;
  return { x, y };
}

// Build a positional encoding entry that pins a literal value onto the base
// scale by reusing the base field + type. Using `datum` lets Vega place a
// literal on the existing scale of `field`.
function literalPos(axis: AxisInfo, value: number | string): AnyRec {
  return { datum: value, field: axis.field, type: axis.type };
}

// Coerce a literal to match the axis type: numbers for quantitative axes,
// strings for temporal/ordinal/nominal — so annotation coords align with the
// base scale regardless of how the agent typed them in JSON. On a LOG scale a
// value <= 0 is invalid and would extend the shared domain to -Infinity (which
// collapses the whole chart), so we clamp it just above zero.
function coerce(axis: AxisInfo, value: number | string): number | string {
  if (axis.type === 'quantitative') {
    let n = typeof value === 'number' ? value : Number(value);
    if (!Number.isFinite(n)) return value;
    if (axis.scaleType === 'log' && n <= 0) n = 1;
    return n;
  }
  return String(value);
}

function pointLayers(
  a: Extract<VisualAnnotation, { type: 'point' }>,
  x: AxisInfo,
  y: AxisInfo,
): AnyRec[] {
  const p = palette();
  const enc = {
    x: literalPos(x, coerce(x, a.x)),
    y: literalPos(y, coerce(y, a.y)),
  };
  // Let the label grow AWAY from the point in the direction the offset points, so
  // labels on the right side of a chart extend leftward (dx<0) instead of running
  // off the edge or into the legend, and vice versa.
  const dx = a.dx ?? 8;
  const dy = a.dy ?? -8;
  const align = dx < 0 ? 'right' : 'left';
  const baseline = dy > 0 ? 'top' : dy < 0 ? 'bottom' : 'middle';
  return [
    {
      mark: {
        type: 'point',
        filled: true,
        size: 52,
        // Neutral high-contrast dot (light fill + dark halo) so the marker reads on
        // ANY chart palette — an accent-blue dot clashed on the warm/orange charts.
        color: p.ink,
        stroke: cssBackground(),
        strokeWidth: 1.5,
        opacity: 0.95,
      },
      encoding: enc,
    },
    {
      mark: {
        type: 'text',
        align,
        baseline,
        dx,
        dy,
        font: FONT_UI,
        fontSize: 11,
        fontWeight: 600,
        color: p.ink,
        // A faint halo so the label stays legible over gridlines/marks.
        stroke: cssBackground(),
        strokeWidth: 3,
        fill: p.ink,
      },
      encoding: { ...enc, text: { value: a.text } },
    },
  ];
}

function thresholdLayers(
  a: Extract<VisualAnnotation, { type: 'x-threshold' | 'y-threshold' }>,
  axis: AxisInfo,
  onX: boolean,
): AnyRec[] {
  const p = palette();
  const pos = literalPos(axis, coerce(axis, a.value));
  const layers: AnyRec[] = [
    {
      mark: {
        type: 'rule',
        color: p.accent,
        strokeWidth: 1.5,
        strokeDash: [5, 4],
        opacity: 0.85,
      },
      encoding: onX ? { x: pos } : { y: pos },
    },
  ];
  if (a.label) {
    // Anchor the label to the rule on its own axis and pin the OTHER axis to a
    // constant pixel position (top for a vertical rule, left for a horizontal
    // one) via a value channel in the ENCODING (never the mark).
    const labelEnc: AnyRec = onX
      ? { x: pos, y: { value: 6 }, text: { value: a.label } }
      : { y: pos, x: { value: 6 }, text: { value: a.label } };
    layers.push({
      mark: {
        type: 'text',
        align: onX ? 'left' : 'left',
        baseline: onX ? 'top' : 'bottom',
        dx: onX ? 6 : 6,
        dy: onX ? 2 : -4,
        font: FONT_UI,
        fontSize: 10.5,
        fontWeight: 600,
        color: p.accent,
        stroke: cssBackground(),
        strokeWidth: 3,
        fill: p.accent,
      },
      encoding: labelEnc,
    });
  }
  return layers;
}

function bandLayers(
  a: Extract<VisualAnnotation, { type: 'x-band' | 'y-band' }>,
  axis: AxisInfo,
  onX: boolean,
): AnyRec[] {
  const p = palette();
  const startVal = coerce(axis, a.start);
  const endVal = coerce(axis, a.end);
  // A band must draw EXACTLY ONCE. Left to inherit the base chart's data it
  // redraws once per row — ~50 stacked copies of a translucent rect compound into
  // a near-solid slab that buries the data. So the band gets its own single
  // synthetic row and positions purely by `datum` on the SHARED x/y scale, with NO
  // `field` (a field ref does a lookup against the empty row and renders nothing).
  const SINGLE = { values: [{}] };
  const startPos: AnyRec = { datum: startVal, type: axis.type };
  // datum literals go on `*` / `*2`; with no opposite-axis encoding the rect spans
  // the full opposite axis.
  const rectEnc: AnyRec = onX
    ? { x: startPos, x2: { datum: endVal } }
    : { y: startPos, y2: { datum: endVal } };
  // 0.14 reads as a gentle, perceptible region. (The old 0.045 was a band-aid for
  // the stacking bug above — at a single rect it's nearly invisible.)
  const layers: AnyRec[] = [
    {
      data: SINGLE,
      mark: { type: 'rect', color: p.accent, opacity: 0.14 },
      encoding: rectEnc,
    },
  ];
  if (a.label) {
    layers.push({
      data: SINGLE,
      mark: {
        type: 'text',
        align: 'left',
        baseline: 'top',
        dx: 6,
        dy: 6,
        font: FONT_UI,
        fontSize: 10.5,
        fontWeight: 600,
        color: p.accent,
        stroke: cssBackground(),
        strokeWidth: 3,
        fill: p.accent,
      },
      encoding: onX
        ? { x: startPos, y: { value: 6 }, text: { value: a.label } }
        : { y: startPos, x: { value: 6 }, text: { value: a.label } },
    });
  }
  return layers;
}

function buildAnnotationLayers(
  annotations: VisualAnnotation[],
  x: AxisInfo | null,
  y: AxisInfo | null,
): AnyRec[] {
  const out: AnyRec[] = [];
  for (const a of annotations) {
    switch (a.type) {
      case 'point':
        if (x && y) out.push(...pointLayers(a, x, y));
        break;
      case 'x-threshold':
        if (x) out.push(...thresholdLayers(a, x, true));
        break;
      case 'y-threshold':
        if (y) out.push(...thresholdLayers(a, y, false));
        break;
      case 'x-band':
        if (x) out.push(...bandLayers(a, x, true));
        break;
      case 'y-band':
        if (y) out.push(...bandLayers(a, y, false));
        break;
    }
  }
  return out;
}

/**
 * Compose annotation layers onto an enhanced spec.
 *
 * @param enhanced   the spec AFTER enhanceSpec ran (may be single-view or layered)
 * @param baseSpec   the ORIGINAL pre-enhanced spec — its encoding is the source
 *                   of truth for the x/y field+scale the annotations must target
 * @param annotations the literal annotations to compose
 */
export function annotateSpec(
  enhanced: VegaLiteSpec,
  baseSpec: VegaLiteSpec,
  annotations?: VisualAnnotation[],
): VegaLiteSpec {
  if (!annotations || annotations.length === 0) return enhanced;

  const e = enhanced as AnyRec;

  // Annotations only make sense on a planar (non-geo, non-faceted) chart. Prefer
  // axes from the base spec; fall back to the enhanced spec if the base lacked
  // encodings (rare). If we can't resolve any axis, leave the chart untouched.
  const baseAxes = readAxes(baseSpec as AnyRec);
  const x = baseAxes.x ?? readAxes(e).x;
  const y = baseAxes.y ?? readAxes(e).y;
  if (!x && !y) return enhanced;

  const annLayers = buildAnnotationLayers(annotations, x, y);
  if (annLayers.length === 0) return enhanced;

  // Merge: if the enhanced spec is already layered, append to its layer array.
  // Otherwise wrap the whole enhanced view (minus the wrapper-level keys we must
  // hoist) as the first base layer, then append annotation layers.
  if (Array.isArray(e.layer)) {
    return { ...e, layer: [...e.layer, ...annLayers] };
  }

  // Hoist keys that must live on the OUTER (unit→layer) spec, not on the inner
  // base view, so the layered spec is valid.
  const {
    width,
    height,
    autosize,
    background,
    title,
    name,
    description,
    $schema,
    config,
    resolve,
    ...baseView
  } = e;

  const outer: AnyRec = {
    ...(name !== undefined ? { name } : {}),
    ...(description !== undefined ? { description } : {}),
    ...($schema !== undefined ? { $schema } : {}),
    ...(width !== undefined ? { width } : {}),
    ...(height !== undefined ? { height } : {}),
    ...(autosize !== undefined ? { autosize } : {}),
    ...(background !== undefined ? { background } : {}),
    ...(title !== undefined ? { title } : {}),
    ...(config !== undefined ? { config } : {}),
    ...(resolve !== undefined ? { resolve } : {}),
    layer: [baseView, ...annLayers],
  };
  return outer as VegaLiteSpec;
}
