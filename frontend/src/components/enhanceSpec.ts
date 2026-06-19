// enhanceSpec — pure transforms that turn a plain agent-authored Vega-Lite spec
// into a richer, interactive, responsive one at render time. Nothing here
// invents data: every field used must already exist in the spec's encodings,
// so the data contract is preserved. Transforms are guarded to only fire on
// simple single-view specs we recognize; anything exotic passes through with
// just responsive sizing applied.

import type { VegaLiteSpec, Column } from '../types/story';
import { hexToRgba, palette } from './chartTheme';
import {
  resolveUnit,
  formatValue,
  axisFormatString,
  unitTitleSuffix,
  type UnitSpec,
} from '../lib/format';
import { datavizFormat } from '../lib/vegaFormat';
import { matchGeometry, SINGLE_STATE_HEIGHT } from '../lib/geometries';

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyRec = Record<string, any>;

// A unit resolver closes over the dataset's columns + rows: an explicit backend
// `unit` on the column wins; otherwise the unit is inferred from the field name
// and values (degrading to a plain number). Built once per spec in enhanceSpecCore
// and threaded to the few transforms that surface units (axes, tooltips, the
// histogram rule label) so the renderer reads units the same way the badge does.
type UnitResolver = (field: unknown) => UnitSpec;

function buildUnitResolver(rows?: AnyRec[], columns?: Column[]): UnitResolver {
  const unitByField = new Map<string, string | undefined>();
  for (const c of columns ?? []) {
    if (c && typeof c.name === 'string') unitByField.set(c.name, c.unit);
  }
  const cache = new Map<string, UnitSpec>();
  return (field: unknown): UnitSpec => {
    if (typeof field !== 'string') return { kind: 'plain' };
    const hit = cache.get(field);
    if (hit) return hit;
    const spec = resolveUnit(unitByField.get(field), field, rows);
    cache.set(field, spec);
    return spec;
  };
}

// Max magnitude of a field across the rows — tunes the d3 axis-format choice
// (thousands separators vs compact vs default).
function fieldExtent(rows: AnyRec[] | undefined, field: unknown): number | undefined {
  if (!rows || typeof field !== 'string') return undefined;
  let max = 0;
  let seen = false;
  for (const r of rows) {
    const v = r?.[field];
    if (typeof v === 'number' && Number.isFinite(v)) {
      seen = true;
      const a = Math.abs(v);
      if (a > max) max = a;
    }
  }
  return seen ? max : undefined;
}

function markType(spec: AnyRec): string | null {
  const m = spec.mark;
  if (!m) return null;
  return typeof m === 'string' ? m : (m.type ?? null);
}

// Faceted / concatenated / repeated views (but NOT a plain `layer`, which sizes
// fine with width:'container'). Encoding-level facets (`encoding.column` /
// `encoding.row`) count too — they compile to a faceted view even though there's
// no top-level `facet` operator.
function isComposite(spec: AnyRec): boolean {
  return !!(
    spec.facet ||
    spec.repeat ||
    spec.concat ||
    spec.hconcat ||
    spec.vconcat ||
    spec.spec ||
    spec.encoding?.column ||
    spec.encoding?.row
  );
}

function isSimpleView(spec: AnyRec): boolean {
  // A single mark + encoding we can safely run the per-mark enhancers on — not
  // layered, faceted, concatenated, or repeated.
  return !!spec.encoding && !spec.layer && !isComposite(spec);
}

// Make a chart fill its container width instead of a fixed pixel width, so it
// never overflows the article column or clips on mobile.
function makeResponsive(spec: AnyRec): AnyRec {
  // Faceted / concat / repeat views do NOT support width:'container' or
  // autosize:'fit' — applying them overflows the layout (a column-faceted bar
  // collapses into one giant full-width bar). Size those by band step instead so
  // each facet renders at its natural width, and leave autosize at Vega's default.
  if (isComposite(spec)) {
    const xType = spec.encoding?.x?.type;
    const xDiscrete = xType === 'nominal' || xType === 'ordinal';
    if (xDiscrete && spec.width === undefined) {
      return { ...spec, width: { step: 30 } };
    }
    return spec;
  }
  const { width: _w, ...rest } = spec;
  return {
    ...rest,
    width: 'container',
    // NB: no `resize: true`. With it, every hover signal re-runs the `fit` layout,
    // and on some specs (scatter + regression line on a log x-axis) the re-fit
    // over-shrinks — the x-axis visibly collapses to a sliver on hover. The charts
    // are static after load; responsiveness to container width comes from
    // width:'container' (vega-embed's ResizeObserver), not this flag.
    autosize: { type: 'fit', contains: 'padding' },
  };
}

// LOG-AXIS HYGIENE. Vega-Lite's default log ticks land at 1,2,3,4,5…×10ⁿ,
// which crowd badly at the low end (e.g. "1,000 10,000 100,000 200,000"
// overlapping). For any quantitative channel on a log scale we (a) cap tick
// density to roughly one decade-marker per power of ten, (b) format ticks with
// SI notation ("~s" → 1k, 10k, 100k), and (c) let overlapping labels drop with
// a minimum gap. Agent-supplied axis settings always win — we only fill blanks.
// Applied recursively so it also reaches hand-authored layered specs (which skip
// the per-mark enhancers).
function isLogChannel(ch: AnyRec | undefined): boolean {
  return !!ch && typeof ch === 'object' && ch.scale?.type === 'log';
}

function tidyLogAxis(channel: AnyRec): AnyRec {
  const axis: AnyRec = { ...(channel.axis ?? {}) };
  // Only fill values the agent didn't set, so authored specs keep their intent.
  if (axis.format === undefined) axis.format = '~s';
  if (axis.tickCount === undefined) axis.tickCount = 5;
  if (axis.labelOverlap === undefined) axis.labelOverlap = true;
  if (axis.labelSeparation === undefined) axis.labelSeparation = 6;
  // Drop the dense minor ticks (2,3,4…) that cause the crowding; keep decade
  // gridlines only, unless the agent asked for values explicitly.
  if (axis.values === undefined && axis.tickMinStep === undefined) {
    axis.grid = axis.grid ?? true;
  }
  return { ...channel, axis };
}

// Does this channel hold a YEAR encoded as a plain NUMBER (not a temporal type)?
// Quantitative year axes are the single most common source of crammed/overlapping
// tick labels: across a wide domain (e.g. 1980–2024) Vega emits a tick every 1–2
// years and the 4-digit labels collide. `labelOverlap` is supposed to thin them,
// but it measures label boxes against the layout width — and with width:'container'
// (we removed autosize.resize to stop the hover-collapse bug) that measurement can
// happen before the container settles, so no labels get dropped. We detect year
// axes by field name and/or by the data (all integer values in a calendar range).
function isYearLikeChannel(ch: AnyRec | undefined, rows?: AnyRec[]): boolean {
  if (!ch || typeof ch !== 'object' || ch.type !== 'quantitative') return false;
  const field = ch.field;
  if (typeof field !== 'string') return false;
  if (/(^|[_\s])(year|yr)s?([_\s]|$)/i.test(field)) return true;
  if (rows && rows.length) {
    let n = 0;
    let inRange = 0;
    for (const r of rows) {
      const v = r?.[field];
      if (typeof v === 'number') {
        n++;
        if (Number.isInteger(v) && v >= 1500 && v <= 2100) inRange++;
      }
    }
    if (n > 0 && inRange === n) return true;
  }
  return false;
}

// PERCENT-AXIS HYGIENE. A quantitative field that is plainly a ratio/return — its
// NAME says so (return/pct/percent/share/rate/ratio/growth/change) AND its VALUES
// are all fractions in [-1, 1] — reads far better on a "%" axis than as raw
// decimals (-0.03 → "-3%"), and the shorter labels crowd less. The value-range
// guard is essential: it keeps a same-named field that carries real units (e.g.
// "vix_daily_change" in index points, values > 1) on its plain numeric axis.
const RATIO_FIELD_RE = /(^|[_\s])(return|returns|pct|percent|share|rate|ratio|growth|change|chg)([_\s]|$)/i;

function isFractionalRatioField(field: unknown, rows?: AnyRec[]): boolean {
  if (typeof field !== 'string' || !RATIO_FIELD_RE.test(field) || !rows || !rows.length) return false;
  let n = 0;
  let sub = 0; // values strictly inside (-1, 1) — i.e. genuine fractions
  for (const r of rows) {
    const v = r?.[field];
    if (typeof v === 'number' && Number.isFinite(v)) {
      n++;
      if (Math.abs(v) > 1) return false; // a real-units field, not a fraction
      if (Math.abs(v) < 1) sub++;
    }
  }
  return n > 0 && sub > 0;
}

// Explicit, decade-aligned tick values for a year axis. tickCount is only a hint —
// over a ~45-year span d3 rounds it up to ~10 five-year ticks whose end labels
// collide ("1980 1985 … 2020 2025"). Round values at a step chosen so ≤ ~8 labels
// fall in the domain make the spacing width-independent and collision-proof.
function yearAxisValues(field: unknown, rows?: AnyRec[]): number[] | undefined {
  if (typeof field !== 'string' || !rows || !rows.length) return undefined;
  let min = Infinity;
  let max = -Infinity;
  let n = 0;
  for (const r of rows) {
    const v = r?.[field];
    if (typeof v === 'number' && Number.isFinite(v)) {
      n++;
      if (v < min) min = v;
      if (v > max) max = v;
    }
  }
  if (n < 2 || max <= min) return undefined;
  const span = max - min;
  const step = [1, 2, 5, 10, 20, 25, 50, 100].find(s => span / s <= 8) ?? 100;
  const out: number[] = [];
  for (let y = Math.ceil(min / step) * step; y <= max; y += step) out.push(y);
  return out.length >= 2 ? out : undefined;
}

// CONTINUOUS-AXIS HYGIENE (non-log). Guarantee positional tick labels never crowd:
// (a) a year-like numeric axis gets an integer format (kills "2,010" commas) and a
//     BOUNDED tickCount — width-independent, so it's robust to the container-resize
//     timing that defeats labelOverlap; (b) every continuous/temporal axis also gets
//     greedy label-overlap removal as a backstop. Agent-supplied settings always win.
function tidyContinuousAxis(channel: AnyRec, rows?: AnyRec[]): AnyRec {
  const axis: AnyRec = { ...(channel.axis ?? {}) };
  if (axis.labelOverlap === undefined) axis.labelOverlap = 'greedy';
  if (isYearLikeChannel(channel, rows)) {
    if (axis.format === undefined) axis.format = 'd';
    // Pin decade-aligned tick values so a multi-decade span can't crowd its labels
    // (the bounded tickCount below is too weak — d3 expands it back to every 5 yrs).
    if (axis.values === undefined && axis.tickCount === undefined) {
      const yv = yearAxisValues(channel.field, rows);
      if (yv) axis.values = yv;
    }
  } else if (axis.format === undefined && isFractionalRatioField(channel.field, rows)) {
    // "~%" trims insignificant zeros (-0.12 → "-12%", not "-12.0%") so the labels
    // stay narrow and crowd less.
    axis.format = '~%';
  }
  // Width-independent crowd guard for EVERY continuous axis — quantitative OR
  // temporal. labelOverlap is supposed to thin labels, but under width:'container'
  // it measures an unsettled width and silently fails, so a wide domain (a 50-year
  // date axis, a scatter x Vega ticks every 0.5) overprints into a smear. A bounded
  // tickCount is independent of the measured width, so the labels can't pile up.
  // Agent-supplied tickCount/values always win.
  if (axis.tickCount === undefined && axis.values === undefined) axis.tickCount = 7;
  return { ...channel, axis };
}

// Decade-spaced tick values for an ORDINAL/band year axis (a heatmap column axis,
// a year bar chart). An ordinal axis labels every category, so 40+ annual columns
// smear "1985 1990 1995 …" together; thin to round-decade years actually present
// in the data. Returns the RAW category values (string or number) so they match the
// scale domain. Undefined when the field isn't year-like or isn't crowded.
function ordinalYearTicks(field: unknown, rows?: AnyRec[]): (string | number)[] | undefined {
  if (typeof field !== 'string' || !rows || !rows.length) return undefined;
  const byYear = new Map<number, string | number>(); // year → its raw cell value
  let nonYear = 0;
  for (const r of rows) {
    const v = r?.[field];
    if (v === undefined || v === null) continue;
    let y: number | undefined;
    if (typeof v === 'number') y = v;
    else if (typeof v === 'string' && /^\d{4}$/.test(v.trim())) y = parseInt(v.trim(), 10);
    if (y !== undefined && Number.isInteger(y) && y >= 1500 && y <= 2100) {
      if (!byYear.has(y)) byYear.set(y, v);
    } else {
      nonYear++;
    }
  }
  if (nonYear > 0) return undefined; // a non-year category snuck in — leave it alone
  const nameYear = /(^|[_\s])(year|yr)s?([_\s]|$)/i.test(field);
  if (!nameYear && byYear.size === 0) return undefined;
  const years = [...byYear.keys()].sort((a, b) => a - b);
  if (years.length <= 8) return undefined; // few enough columns to label every one
  for (const step of [5, 10, 20, 25, 50]) {
    const picked = years.filter(y => y % step === 0);
    if (picked.length >= 2 && picked.length <= 8) return picked.map(y => byYear.get(y)!);
  }
  return undefined;
}

// Thin a crowded ordinal/band year axis to decade labels. Respects an author tick
// list that is already sparse (≤8); only overrides a dense one (the crowding cause).
function tidyOrdinalYearAxis(channel: AnyRec, rows?: AnyRec[]): AnyRec {
  const av = channel.axis?.values;
  if (Array.isArray(av) && av.length <= 8) return channel; // author already sparse
  const ticks = ordinalYearTicks(channel.field, rows);
  if (!ticks) return channel;
  const axis: AnyRec = { ...(channel.axis ?? {}), values: ticks };
  if (axis.labelAngle === undefined) axis.labelAngle = 0;
  return { ...channel, axis };
}

// Dispatch axis hygiene by scale/type: log axes get decade tidying, other
// continuous (quantitative/temporal) axes get the crowd-proofing above, and an
// ordinal/band year axis gets its labels thinned to decades.
function tidyAxis(channel: AnyRec | undefined, rows?: AnyRec[]): AnyRec | undefined {
  if (!channel || typeof channel !== 'object') return channel;
  if (isLogChannel(channel)) return tidyLogAxis(channel);
  if (channel.type === 'quantitative' || channel.type === 'temporal') {
    return tidyContinuousAxis(channel, rows);
  }
  if (channel.type === 'ordinal' || channel.type === 'nominal') {
    return tidyOrdinalYearAxis(channel, rows);
  }
  return channel;
}

// Apply axis hygiene to every positional channel in a spec tree. Recurses through
// layered / concatenated / faceted subtrees so it reaches hand-authored composite
// specs too (which skip the per-mark enhancers entirely) — this is what makes the
// no-crowded-axis guarantee STRUCTURAL: it holds for any chart shape the agent ships.
function tidyAxesInView(spec: AnyRec, rows?: AnyRec[]): AnyRec {
  if (!spec || typeof spec !== 'object') return spec;
  let next = spec;
  const enc: AnyRec | undefined = spec.encoding;
  if (enc) {
    let encNext = enc;
    for (const ch of ['x', 'y'] as const) {
      const tidied = tidyAxis(enc[ch], rows);
      if (tidied !== enc[ch]) {
        if (encNext === enc) encNext = { ...enc };
        encNext[ch] = tidied;
      }
    }
    if (encNext !== enc) next = { ...next, encoding: encNext };
  }
  // Recurse into layered / concatenated / faceted subtrees.
  for (const key of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
    const arr = (next as AnyRec)[key];
    if (Array.isArray(arr)) {
      const mapped = arr.map(s => tidyAxesInView(s, rows));
      if (mapped.some((s, i) => s !== arr[i])) next = { ...next, [key]: mapped };
    }
  }
  if ((next as AnyRec).spec) {
    const inner = tidyAxesInView((next as AnyRec).spec, rows);
    if (inner !== (next as AnyRec).spec) next = { ...next, spec: inner };
  }
  return next;
}

// Would a unit suffix on this (humanized) title be redundant — the title already
// says "%", "$", "price", etc.? Avoids ugly "Yoy pct (%)" / "Gas price ($)".
// Is this title merely the field name re-spaced (so it carries no thought beyond
// what humanizeField would produce, and can be safely re-cased for acronyms)?
// "New yoy" for new_yoy → true; "All-items CPI 12-month % change" → false.
function isNaiveFieldTitle(title: unknown, field: string): boolean {
  if (typeof title !== 'string') return false;
  const norm = (s: string) => s.toLowerCase().replace(/[_\-\s]+/g, '');
  return norm(title) === norm(field);
}

function titleConveysUnit(title: string, spec: UnitSpec): boolean {
  const t = title.toLowerCase();
  switch (spec.kind) {
    case 'percent':
    case 'fraction':
      return /%|percent|\bpct\b/.test(t);
    case 'currency':
      return /\$|price|cost|usd|dollar/.test(t);
    case 'multiple':
      return /×|multiple/.test(t);
    case 'temperature':
      return /°|celsius|fahrenheit|temp/.test(t);
    default:
      return false;
  }
}

// UNIT HYGIENE on a positional quantitative channel: (a) set a d3 axis format
// derived from the unit when none is set (currency "$,.0f", large counts "~s"),
// and (b) when the axis title is BARE (the author wrote none, so Vega would show
// the humanized field name), append the unit — "Gas price ($/gal)", "Used CPI
// (index 2000-01=100)". An author-written title (which usually already embeds the
// unit) is never touched, and a redundant suffix is suppressed. Mostly inert until
// the backend stamps explicit units; correct and ready the moment it does.
function applyUnitToChannel(channel: AnyRec | undefined, unitOf: UnitResolver, rows?: AnyRec[]): AnyRec | undefined {
  if (!channel || typeof channel !== 'object' || channel.type !== 'quantitative') return channel;
  const field = channel.field;
  if (typeof field !== 'string') return channel;
  const spec = unitOf(field);
  const axis: AnyRec = { ...(channel.axis ?? {}) };
  let changed = false;
  if (axis.format === undefined) {
    const fmt = axisFormatString(spec, fieldExtent(rows, field));
    if (fmt) {
      axis.format = fmt;
      changed = true;
    }
  }
  // When the axis title is bare — or is merely the field name re-spaced ("New yoy",
  // which the agent often emits) — set an explicit humanized title with acronyms
  // intact ("New YoY") plus the unit suffix when it adds information. A genuine
  // descriptive author title ("12-month % change") is preserved.
  const authorTitle = channel.title ?? axis.title;
  if (authorTitle === undefined || isNaiveFieldTitle(authorTitle, field)) {
    const base = humanizeField(field);
    const suffix = unitTitleSuffix(spec);
    const redundant =
      !suffix || (titleConveysUnit(base, spec) && !(spec.kind === 'currency' && spec.label));
    axis.title = redundant ? base : `${base} ${suffix}`;
    changed = true;
  } else if (typeof authorTitle === 'string') {
    // A genuine descriptive title is kept, but still re-case stray acronyms the
    // backend left lower-cased ("Djf temp f (within entity)" → "DJF temp f …").
    const recased = recaseAcronyms(authorTitle);
    if (recased !== authorTitle) {
      axis.title = recased;
      changed = true;
    }
  }
  return changed ? { ...channel, axis } : channel;
}

// Humanize a bare legend title on a color/fill channel ("Cpi yoy" → "CPI YoY"),
// leaving an author-written title alone. Segment/era entry relabeling is handled
// separately, afterward.
function humanizeLegendTitle(channel: AnyRec | undefined): AnyRec | undefined {
  if (!channel || typeof channel !== 'object' || typeof channel.field !== 'string') return channel;
  const legend: AnyRec = { ...(channel.legend ?? {}) };
  if (legend.title === false) return channel; // legend explicitly hidden
  const current = legend.title ?? channel.title;
  // A genuine descriptive author title wins; a bare or naive field-name title is
  // upgraded ("Cpi yoy" → "CPI YoY").
  if (current !== undefined && current !== channel.field && !isNaiveFieldTitle(current, channel.field)) {
    // Descriptive author legend title kept; only re-case stray acronyms.
    if (typeof current === 'string') {
      const recased = recaseAcronyms(current);
      if (recased !== current) {
        legend.title = recased;
        return { ...channel, legend };
      }
    }
    return channel;
  }
  legend.title = humanizeField(channel.field);
  return { ...channel, legend };
}

// Apply unit hygiene to every positional channel in a spec tree (recurses through
// layer/concat/facet subtrees, like tidyAxesInView).
function applyUnitsInView(spec: AnyRec, unitOf: UnitResolver, rows?: AnyRec[]): AnyRec {
  if (!spec || typeof spec !== 'object') return spec;
  let next = spec;
  const enc: AnyRec | undefined = spec.encoding;
  if (enc) {
    let encNext = enc;
    for (const ch of ['x', 'y'] as const) {
      const tidied = applyUnitToChannel(enc[ch], unitOf, rows);
      if (tidied !== enc[ch]) {
        if (encNext === enc) encNext = { ...enc };
        encNext[ch] = tidied;
      }
    }
    for (const ch of ['color', 'fill'] as const) {
      const tidied = humanizeLegendTitle(enc[ch]);
      if (tidied !== enc[ch]) {
        if (encNext === enc) encNext = { ...enc };
        encNext[ch] = tidied;
      }
    }
    if (encNext !== enc) next = { ...next, encoding: encNext };
  }
  for (const key of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
    const arr = (next as AnyRec)[key];
    if (Array.isArray(arr)) {
      const mapped = arr.map(s => applyUnitsInView(s, unitOf, rows));
      if (mapped.some((s, i) => s !== arr[i])) next = { ...next, [key]: mapped };
    }
  }
  if ((next as AnyRec).spec) {
    const inner = applyUnitsInView((next as AnyRec).spec, unitOf, rows);
    if (inner !== (next as AnyRec).spec) next = { ...next, spec: inner };
  }
  return next;
}

// Integer-coded segmentation color fields (segment/era/cluster…) render a legend
// of raw indices "0 / 1 / 2", which is meaningless to a reader. When the field's
// values are consecutive non-negative integers, relabel the legend to human,
// 1-indexed entries with a readable title ("Era 1 / 2 / 3", "Group 1 / 2 / 3").
// Backend semantic labels (e.g. the year range per era) would be better still;
// this is the honest frontend ceiling without inventing meaning.
const ERA_FIELD_RE = /(^|_)(segment|era|regime|phase|epoch)$/i;
const GROUP_FIELD_RE = /(^|_)(cluster|group|grp|typology)$/i;

function segmentPrefix(field: unknown): string | null {
  if (typeof field !== 'string') return null;
  if (ERA_FIELD_RE.test(field)) return 'Era';
  if (GROUP_FIELD_RE.test(field)) return 'Group';
  return null;
}

// Sorted distinct values of a field across rows, but only when every value is a
// non-negative integer (possibly nominal-string-coded "0"/"1"); else null.
function integerLevels(rows: AnyRec[] | undefined, field: string): number[] | null {
  if (!rows || !rows.length) return null;
  const set = new Set<number>();
  for (const r of rows) {
    const raw = r?.[field];
    const v =
      typeof raw === 'number' ? raw : typeof raw === 'string' && raw.trim() !== '' ? Number(raw) : NaN;
    if (!Number.isInteger(v) || v < 0) return null;
    set.add(v);
  }
  return set.size ? [...set].sort((a, b) => a - b) : null;
}

function relabelChannelLegend(channel: AnyRec | undefined, rows?: AnyRec[]): AnyRec | undefined {
  if (!channel || typeof channel !== 'object') return channel;
  const prefix = segmentPrefix(channel.field);
  if (!prefix) return channel;
  const levels = integerLevels(rows, channel.field as string);
  if (!levels || levels.length < 2 || levels.length > 12) return channel;
  const offset = 1 - levels[0]; // 0-indexed data → +1; already 1-indexed → +0
  const legend: AnyRec = { ...(channel.legend ?? {}) };
  if (legend.title === undefined || legend.title === channel.field) legend.title = prefix;
  if (legend.labelExpr === undefined) {
    legend.labelExpr = `'${prefix} ' + (toNumber(datum.value) + ${offset})`;
  }
  return { ...channel, legend };
}

// Apply legend relabeling to every color/fill channel in a spec tree.
function relabelSegmentLegends(spec: AnyRec, rows?: AnyRec[]): AnyRec {
  if (!spec || typeof spec !== 'object') return spec;
  let next = spec;
  const enc: AnyRec | undefined = spec.encoding;
  if (enc) {
    let encNext = enc;
    for (const ch of ['color', 'fill'] as const) {
      const relabeled = relabelChannelLegend(enc[ch], rows);
      if (relabeled !== enc[ch]) {
        if (encNext === enc) encNext = { ...enc };
        encNext[ch] = relabeled;
      }
    }
    if (encNext !== enc) next = { ...next, encoding: encNext };
  }
  for (const key of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
    const arr = (next as AnyRec)[key];
    if (Array.isArray(arr)) {
      const mapped = arr.map(s => relabelSegmentLegends(s, rows));
      if (mapped.some((s, i) => s !== arr[i])) next = { ...next, [key]: mapped };
    }
  }
  if ((next as AnyRec).spec) {
    const inner = relabelSegmentLegends((next as AnyRec).spec, rows);
    if (inner !== (next as AnyRec).spec) next = { ...next, spec: inner };
  }
  return next;
}

function seriesColor(spec: AnyRec, fallback: string): string {
  const m = spec.mark;
  if (m && typeof m === 'object' && typeof m.color === 'string') return m.color;
  return fallback;
}

// LEVEL-LINE ZERO HYGIENE. A line of values that sit far above zero (an index
// level, a price, a VIX) gets crushed into a flat band at the top of the panel
// when Vega's default zero-anchored y is kept — the very movement the chart
// exists to show (a few-percent drift, a sharp dip) becomes invisible. When the
// y data is STRICTLY POSITIVE and occupies the top portion of a zero-based axis
// (min/max above a threshold), drop the zero baseline so the variation fills the
// panel. Conservative by construction: bail when the agent already set a scale
// (their intent wins), when the data crosses zero (a meaningful crossing there,
// e.g. returns), or when the band already spans most of the axis (zero is fine).
// rows-driven, so it cannot misfire on a spec shape alone.
const LEVEL_LINE_ZERO_RATIO = 0.5;

function dropZeroForLevelLine(yCh: AnyRec | undefined, rows?: AnyRec[]): AnyRec | undefined {
  if (!yCh || typeof yCh !== 'object' || yCh.type !== 'quantitative') return yCh;
  if (yCh.scale !== undefined) return yCh; // author intent wins
  const field = yCh.field;
  if (typeof field !== 'string' || !rows || rows.length < 3) return yCh;
  let min = Infinity;
  let max = -Infinity;
  let n = 0;
  for (const r of rows) {
    const v = r?.[field];
    if (typeof v === 'number' && Number.isFinite(v)) {
      n++;
      if (v < min) min = v;
      if (v > max) max = v;
    }
  }
  if (n < 3 || min <= 0 || max <= min) return yCh; // need a strictly-positive spread
  if (min / max < LEVEL_LINE_ZERO_RATIO) return yCh; // data reaches toward zero → keep baseline
  return { ...yCh, scale: { zero: false } };
}

// The interactive hover shared by every line/area chart, mirroring the multi-series
// pattern. NEAREST-BY-X-ONLY: a FULL-HEIGHT crosshair rule (encodes x, never y)
// carries BOTH the nearest-x selection and the tooltip. Because the rule spans the
// plot height, the hover voronoi is vertical strips, so the tooltip fires anywhere
// along a column — you never have to land on the line itself. A second layer puts an
// emphasized dot on the line at the hovered x.
function lineHoverLayers(
  xEnc: AnyRec | undefined,
  yEnc: AnyRec | undefined,
  tooltip: unknown,
  emphasisColor: string,
  emphasisSize = 110,
): AnyRec[] {
  const xField = (xEnc as AnyRec)?.field;
  return [
    {
      params: [
        {
          name: 'hover',
          select: { type: 'point', fields: [xField], nearest: true, on: 'pointerover', clear: 'pointerout' },
        },
      ],
      mark: { type: 'rule', color: palette().inkMuted, strokeWidth: 1, strokeDash: [3, 3] },
      encoding: {
        x: xEnc,
        opacity: { condition: { value: 0.8, param: 'hover', empty: false }, value: 0 },
        tooltip,
      },
    },
    {
      transform: [{ filter: { param: 'hover', empty: false } }],
      mark: { type: 'point', filled: true, color: emphasisColor, size: emphasisSize, stroke: cssBackground(), strokeWidth: 2 },
      encoding: { x: xEnc, y: yEnc },
    },
  ];
}

// Upgrade a single-series LINE into a layered gradient-area + smooth line +
// interactive crosshair (vertical rule, emphasized nearest point, tooltip).
function enhanceLine(spec: AnyRec, rows?: AnyRec[]): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const xField = enc.x?.field;
  if (!xField) return spec; // can't build a hover selection without an x field
  const color = seriesColor(spec, palette().accent);
  // Drop the zero baseline for a far-from-zero level series so its movement is
  // legible instead of crushed into a flat band at the top of the panel.
  const yEnc = dropZeroForLevelLine(enc.y, rows);
  const droppedZero = yEnc !== enc.y;
  const tooltip = enc.tooltip ?? [enc.x, yEnc].filter(Boolean);

  // Area fills toward a zero baseline — meaningless (and ugly) on a log scale,
  // so only add the gradient fill on linear y scales. AND skip it when we dropped
  // the zero baseline: an area mark re-forces zero into the shared scale (undoing
  // the fix), and a fill to a non-zero false baseline misreads as magnitude — a
  // bare line is the honest, legible choice for a price/index/level series.
  const yScaleType = enc.y?.scale?.type;
  const wantArea = yScaleType !== 'log' && !droppedZero;

  // Shared positional encoding for every layer.
  const baseEnc = { x: enc.x, y: yEnc };

  const layers: AnyRec[] = [];

  if (wantArea) {
    layers.push({
      mark: {
        type: 'area',
        interpolate: 'monotone',
        line: false,
        color: {
          x1: 1, y1: 1, x2: 1, y2: 0,
          gradient: 'linear',
          stops: [
            { offset: 0, color: hexToRgba(color, 0) },
            { offset: 1, color: hexToRgba(color, 0.28) },
          ],
        },
      },
      encoding: baseEnc,
    });
  }

  // The line itself — smooth, rounded.
  layers.push({
    mark: {
      type: 'line',
      interpolate: 'monotone',
      color,
      strokeWidth: 2.5,
      strokeCap: 'round',
      strokeJoin: 'round',
    },
    encoding: baseEnc,
  });

  // Resting points along the line.
  layers.push({
    mark: { type: 'point', filled: true, color, size: 36, opacity: 0.9 },
    encoding: baseEnc,
  });

  // Interactive nearest-x crosshair + tooltip (selector encodes x only, so the
  // hover fires anywhere along the x column, not just dead-on a vertex).
  layers.push(...lineHoverLayers(enc.x, yEnc, tooltip, color, 110));

  const { mark: _m, encoding: _e, ...rest } = spec;
  return { ...rest, layer: layers };
}

// Pick a solid accent for an area chart's crosshair/point: the agent's gradient
// areas carry their line color (`mark.line.color`) or a solid `mark.color`.
function areaAccent(spec: AnyRec): string {
  const m = spec.mark;
  if (m && typeof m === 'object') {
    if (m.line && typeof m.line === 'object' && typeof m.line.color === 'string') return m.line.color;
    if (typeof m.color === 'string') return m.color;
  }
  return palette().accent;
}

// Single-series AREA: keep the agent's filled/gradient area exactly as authored,
// but layer on the same interactive crosshair the line charts get — a nearest-x
// hover with a vertical rule, an emphasized point on the area's edge, and a
// tooltip. Without this an area chart has zero hover affordance.
function enhanceArea(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const xField = enc.x?.field;
  if (!xField) return spec; // need an x field to build the hover selection
  const accent = areaAccent(spec);
  const tooltip = enc.tooltip ?? [enc.x, enc.y].filter(Boolean);
  const baseEnc = { x: enc.x, y: enc.y };

  const layers: AnyRec[] = [
    // The original area mark, untouched (preserves the gradient + line styling).
    { mark: spec.mark, encoding: baseEnc },
    // Nearest-x crosshair + tooltip (selector is x-only, same as the line path).
    ...lineHoverLayers(enc.x, enc.y, tooltip, accent, 90),
  ];

  const { mark: _m, encoding: _e, ...rest } = spec;
  return { ...rest, layer: layers };
}

// Upgrade a single-series BAR with hover emphasis (non-hovered bars dim) and
// value labels at the end of each bar.
//
// Value labels are dropped when the chart has more than VALUE_LABEL_CAP categories:
// on a typical container width, ~12+ thin bars leave too little horizontal space
// between bar centres for the text to fit without collision — a smear is worse
// than no label (the y-axis already conveys magnitude).
const VALUE_LABEL_CAP = 12;

function enhanceBar(spec: AnyRec, rows?: AnyRec[], unitOf?: UnitResolver): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const color = seriesColor(spec, palette().accent);
  const tooltip = enc.tooltip;

  // Detect orientation: horizontal bars have quantitative x + nominal/ordinal y.
  const horizontal =
    enc.x?.type === 'quantitative' && (enc.y?.type === 'nominal' || enc.y?.type === 'ordinal');
  const valueEnc = horizontal ? enc.x : enc.y;
  const valueField = valueEnc?.field;
  // Categorical position field (the bar's domain axis).
  const catField = horizontal ? enc.y?.field : enc.x?.field;

  const markBase = typeof spec.mark === 'object' ? spec.mark : {};

  const hoverParam = {
    name: 'barhover',
    select: { type: 'point', on: 'pointerover', clear: 'pointerout' },
  };

  const barLayer: AnyRec = {
    params: [hoverParam],
    mark: {
      ...markBase,
      type: 'bar',
      color,
      cornerRadiusEnd: 3,
    },
    encoding: {
      ...enc,
      opacity: {
        condition: { param: 'barhover', value: 1, empty: true },
        value: 0.55,
      },
    },
  };

  const layers: AnyRec[] = [barLayer];

  // Value labels — only when we can identify the quantitative field AND the
  // category count is small enough to avoid collision.
  const catCount = catField ? distinctValues(rows, catField).length : 0;
  const tooManyBars = catField && catCount > VALUE_LABEL_CAP;

  if (valueField && !tooManyBars) {
    const labelEnc: AnyRec = horizontal
      ? { x: enc.x, y: enc.y }
      : { x: enc.x, y: enc.y };
    layers.push({
      mark: {
        type: 'text',
        align: horizontal ? 'left' : 'center',
        baseline: horizontal ? 'middle' : 'bottom',
        dx: horizontal ? 6 : 0,
        dy: horizontal ? 0 : -6,
        fontSize: 11,
        font: '"Libre Franklin", system-ui, sans-serif',
        fontWeight: 600,
        color: palette().inkMuted,
      },
      encoding: {
        ...labelEnc,
        // Value label via the central formatter (`dataviz`), not d3 `~s` — same
        // engine + unit as the badge, no 6-sig-fig false precision.
        text: {
          field: valueField,
          type: 'quantitative',
          ...datavizFormat(unitOf ? unitOf(valueField) : ({ kind: 'plain' } as UnitSpec)),
        },
        tooltip,
      },
    });
  }

  const { mark: _m, encoding: _e, ...rest } = spec;
  return { ...rest, layer: layers };
}

// A multi-series chart distinguishes lines/bars by a categorical channel.
function hasSeries(enc: AnyRec): boolean {
  return !!(enc.color?.field || enc.detail?.field);
}

// BUMP CHART: rank-over-time. A multi-series line whose y is a RANK (1 = best).
// The "leaderboard inverts" view. We detect it by the y field name so it doesn't
// hijack ordinary time-series lines, then flip the y-axis (rank 1 on top), force
// integer ticks, emphasize each rank node, and label each series at its last x.
function isBumpChart(spec: AnyRec): boolean {
  const enc: AnyRec = spec.encoding ?? {};
  const series = !!(enc.color?.field || enc.detail?.field);
  const yField = enc.y?.field;
  const yRank = typeof yField === 'string' && /(^|[_\s])(rank|position|place|standing)s?([_\s]|$)/i.test(yField);
  const xOk = ['temporal', 'quantitative', 'ordinal'].includes(enc.x?.type);
  return series && yRank && xOk;
}

function enhanceBump(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const series = enc.color ?? enc.detail;
  const labelField = series?.field;
  const xField = enc.x?.field;
  const font = '"Libre Franklin", system-ui, sans-serif';

  // Flip the rank axis so #1 sits at the TOP, drop the 0 baseline (ranks start at
  // 1), and keep ticks on whole ranks.
  const yEnc: AnyRec = {
    ...enc.y,
    scale: { ...(enc.y?.scale ?? {}), reverse: true, zero: false },
    axis: { format: 'd', tickMinStep: 1, ...(enc.y?.axis ?? {}) },
  };
  // The end labels identify each line, so the color legend is redundant clutter
  // (and collides with the labels) — hide it but keep the colors.
  const colorEnc = enc.color ? { ...enc.color, legend: null } : enc.color;
  const baseEnc: AnyRec = { x: enc.x, y: yEnc, color: colorEnc, detail: enc.detail };
  const tooltip = enc.tooltip ?? defaultTooltip(enc);

  const layers: AnyRec[] = [
    {
      mark: { type: 'line', interpolate: 'monotone', strokeWidth: 2.5, strokeCap: 'round', strokeJoin: 'round' },
      encoding: baseEnc,
    },
    {
      mark: { type: 'point', filled: true, size: 62, stroke: cssBackground(), strokeWidth: 1 },
      encoding: { ...baseEnc, tooltip },
    },
  ];

  // Label each series at its final x (so the lines are identifiable without a
  // legend). joinaggregate max → robust to row order. Two layers: halo (bottom)
  // + foreground text (top) so overlapping labels remain legible.
  if (labelField && xField) {
    const endLabelTransform = [
      { joinaggregate: [{ op: 'max', field: xField, as: '__maxX' }], groupby: [labelField] },
      { filter: `datum[${JSON.stringify(xField)}] === datum.__maxX` },
    ];
    const endLabelEncoding = { ...baseEnc, text: { field: labelField } };
    const bg = cssBackground();
    layers.push({
      transform: endLabelTransform,
      mark: { type: 'text', align: 'left', baseline: 'middle', dx: 8, font, fontSize: 10.5, fontWeight: 600, fill: bg, stroke: bg, strokeWidth: 3 },
      encoding: endLabelEncoding,
    });
    layers.push({
      transform: endLabelTransform,
      mark: { type: 'text', align: 'left', baseline: 'middle', dx: 8, font, fontSize: 10.5, fontWeight: 600 },
      encoding: endLabelEncoding,
    });
  }

  const { mark: _m, encoding: _e, ...rest } = spec;
  return { ...rest, layer: layers };
}

// CONNECTED SCATTERPLOT: a line whose BOTH axes are quantitative metrics and
// whose point order comes from a time field (encoding.order, or a temporal
// detail/key). The path traces a trajectory through metric-space, so we mute
// the connecting path and emphasize the points (optionally year-labeled). This
// is distinct from an ordinary time-series line (x is temporal/ordinal there).
function isConnectedScatter(spec: AnyRec): boolean {
  const enc: AnyRec = spec.encoding ?? {};
  const bothQuant = enc.x?.type === 'quantitative' && enc.y?.type === 'quantitative';
  const orderField = enc.order?.field ?? (enc.detail?.type === 'temporal' ? enc.detail?.field : null);
  return !!(bothQuant && orderField);
}

// SLOPE CHART: two-period lines, one per category. We can't count x-positions
// from the spec alone (no data here), and an ordinary multi-series time line
// also has a categorical x + series — so to avoid hijacking those we only treat
// a line as a slope chart when the spec OPTS IN, via an explicit two-value
// `encoding.x.sort` (the two periods) or `encoding.x.scale.domain` of length 2.
// This is a deliberate clean hook over a fragile heuristic.
function isSlopeChart(spec: AnyRec): boolean {
  const enc: AnyRec = spec.encoding ?? {};
  const xCategorical = enc.x?.type === 'ordinal' || enc.x?.type === 'nominal';
  const yQuant = enc.y?.type === 'quantitative';
  const series = !!(enc.color?.field || enc.detail?.field);
  const twoPeriods =
    (Array.isArray(enc.x?.sort) && enc.x.sort.length === 2) ||
    (Array.isArray(enc.x?.scale?.domain) && enc.x.scale.domain.length === 2);
  return !!(xCategorical && yQuant && series && twoPeriods);
}

// Style a connected scatterplot: muted ordered path + emphasized points, with
// optional year/time labels at each point when an order/time field exists.
function enhanceConnectedScatter(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const color = seriesColor(spec, palette().accent);
  const orderField = enc.order?.field ?? (enc.detail?.type === 'temporal' ? enc.detail?.field : null);
  const baseEnc: AnyRec = { x: enc.x, y: enc.y };
  if (enc.order) baseEnc.order = enc.order;
  if (enc.detail) baseEnc.detail = enc.detail;
  const tooltip = enc.tooltip ?? defaultTooltip(enc);

  const layers: AnyRec[] = [
    {
      mark: {
        type: 'line',
        interpolate: 'cardinal',
        color: palette().inkMuted,
        strokeWidth: 1.5,
        opacity: 0.55,
      },
      encoding: baseEnc,
    },
    {
      mark: { type: 'point', filled: true, color, size: 80, opacity: 0.95, stroke: cssBackground(), strokeWidth: 0.8 },
      encoding: { ...baseEnc, tooltip },
    },
  ];

  // Year labels next to each point, when we have an ordering field to label by.
  if (orderField) {
    layers.push({
      mark: {
        type: 'text',
        align: 'left',
        baseline: 'middle',
        dx: 7,
        dy: -2,
        font: '"Libre Franklin", system-ui, sans-serif',
        fontSize: 10,
        fontWeight: 600,
        color: palette().inkMuted,
      },
      encoding: { x: enc.x, y: enc.y, text: { field: orderField } },
    });
  }

  const { mark: _m, encoding: _e, ...rest } = spec;
  return { ...rest, layer: layers };
}

// Style a slope chart: thin per-category lines + points + end labels. We keep
// the agent's series channel and add value/category labels at the period ends.
function enhanceSlopeChart(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const series = enc.color ?? enc.detail;
  const baseEnc: AnyRec = { x: enc.x, y: enc.y };
  if (enc.color) baseEnc.color = enc.color;
  if (enc.detail) baseEnc.detail = enc.detail;
  const tooltip = enc.tooltip ?? defaultTooltip(enc);
  const labelField = series?.field;
  const xField = enc.x?.field;

  const layers: AnyRec[] = [
    {
      mark: { type: 'line', strokeWidth: 1.5, opacity: 0.85, strokeCap: 'round' },
      encoding: baseEnc,
    },
    {
      mark: { type: 'point', filled: true, size: 44, opacity: 0.95 },
      encoding: { ...baseEnc, tooltip },
    },
  ];

  // End labels at the rightmost period, identifying each category line.
  // joinaggregate max → labels the true last period regardless of row order
  // (an unsorted last_value window would label the last TABLE ROW instead).
  // Two layers: halo (bottom) + foreground text (top) for legibility under overlap.
  if (labelField && xField) {
    const endLabelTransform = [
      { joinaggregate: [{ op: 'max', field: xField, as: '__maxX' }], groupby: [labelField] },
      { filter: `datum[${JSON.stringify(xField)}] === datum.__maxX` },
    ];
    const endLabelEncoding = { ...baseEnc, text: { field: labelField } };
    const bg = cssBackground();
    layers.push({
      transform: endLabelTransform,
      mark: {
        type: 'text',
        align: 'left',
        baseline: 'middle',
        dx: 8,
        font: '"Libre Franklin", system-ui, sans-serif',
        fontSize: 10.5,
        fontWeight: 600,
        fill: bg,
        stroke: bg,
        strokeWidth: 3,
      },
      encoding: endLabelEncoding,
    });
    layers.push({
      transform: endLabelTransform,
      mark: {
        type: 'text',
        align: 'left',
        baseline: 'middle',
        dx: 8,
        font: '"Libre Franklin", system-ui, sans-serif',
        fontSize: 10.5,
        fontWeight: 600,
      },
      encoding: endLabelEncoding,
    });
  }

  const { mark: _m, encoding: _e, ...rest } = spec;
  return { ...rest, layer: layers };
}

function defaultTooltip(enc: AnyRec): AnyRec[] {
  return [enc.x, enc.y, enc.color, enc.size].filter(Boolean);
}

// Distinct values of a field, in stable sorted order, from the sourced rows.
function distinctValues(rows: AnyRec[] | undefined, field: string): unknown[] {
  if (!rows || !field) return [];
  const seen = new Set<unknown>();
  for (const r of rows) {
    const v = r?.[field];
    if (v !== undefined && v !== null) seen.add(v);
  }
  return [...seen].sort((a, b) => String(a).localeCompare(String(b)));
}

// Multi-series LINE: smooth colored lines (palette via theme range.category) +
// resting points + a nearest-x hover that, crucially, shows EVERY series' value
// at the hovered x in ONE shared tooltip — not just the single nearest point.
//
// This is the canonical Vega-Lite multi-series-tooltip pattern: a `pivot`
// transform reshapes the long table into one row per x with a column per series,
// and a single `rule` carries (a) the `nearest` selection that positions the
// crosshair and (b) an `encoding.tooltip` array listing every series column.
// Crucially the tooltip lives in ENCODING (not on the mark): paired with a
// `nearest` point selection, Vega shows it for the nearest datum from ANYWHERE in
// the plot, instead of only when the pointer is dead-on the 1px rule. Building
// that explicit tooltip array needs the series names, which we enumerate from the
// sourced `rows`. If rows aren't available we fall back to a single-point tooltip.
function enhanceMultiSeriesLine(spec: AnyRec, rows?: AnyRec[], unitOf?: UnitResolver): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const xField = enc.x?.field;
  const yField = enc.y?.field;
  const seriesField = enc.color?.field ?? enc.detail?.field;
  // We can label each series at its final x when there's a series field AND an x to take the
  // max of — that direct, in-place label beats a color legend (a lookup task on a phone).
  const hasEndLabels = !!(seriesField && xField);
  // When end-of-line labels identify each line, the color legend is redundant clutter — hide
  // it but keep the colors (mirrors the bump/slope labelers).
  const colorEnc = hasEndLabels && enc.color ? { ...enc.color, legend: null } : enc.color;
  const baseEnc = { x: enc.x, y: enc.y, color: colorEnc, detail: enc.detail };
  const tooltip = enc.tooltip ?? defaultTooltip(enc);
  const seriesVals = seriesField ? distinctValues(rows, seriesField) : [];

  const layers: AnyRec[] = [
    {
      mark: {
        type: 'line',
        interpolate: 'monotone',
        strokeWidth: 2.25,
        strokeCap: 'round',
        strokeJoin: 'round',
      },
      encoding: baseEnc,
    },
    {
      mark: { type: 'point', filled: true, size: 30, opacity: 0.85 },
      encoding: baseEnc,
    },
  ];

  // All-series shared tooltip: needs x, y, a series field, and the series names.
  if (xField && yField && seriesField && seriesVals.length > 0) {
    const hoverParam = {
      name: 'hover',
      select: {
        type: 'point',
        fields: [xField],
        nearest: true,
        on: 'pointerover',
        clear: 'pointerout',
      },
    };
    // One tooltip row for x, then one per series (value column from the pivot).
    const xIsQuant = enc.x?.type === 'quantitative';
    // Each pivoted series column carries the Y field's unit; route it through the
    // central formatter (`dataviz`) instead of the raw y-axis d3 format, so the
    // hovered value reads like the badge — no 6-sig-fig `~s` noise.
    const yValueFmt = datavizFormat(unitOf ? unitOf(yField) : ({ kind: 'plain' } as UnitSpec));
    const tipArray: AnyRec[] = [
      {
        field: xField,
        type: enc.x?.type ?? 'quantitative',
        title: humanizeField(String(xField)),
        ...(xIsQuant ? { format: 'd' } : {}),
      },
      ...seriesVals.map(v => ({
        field: String(v),
        type: 'quantitative',
        // Pin the row label to the RAW series value. Without this Vega derives a
        // humanized title (e.g. "Sub-Saharan Africa" -> "Sub Saharan Africa"),
        // which would no longer match the color-scale domain value the tooltip
        // swatch is keyed on, leaving that row swatch-less.
        title: String(v),
        ...yValueFmt,
      })),
    ];
    // Emphasize the point on EVERY series at the hovered x (not just the nearest).
    layers.push({
      transform: [{ filter: { param: 'hover', empty: false } }],
      mark: { type: 'point', filled: true, size: 90, stroke: cssBackground(), strokeWidth: 1.5 },
      encoding: baseEnc,
    });
    // The crosshair rule carries the selection + the shared multi-series tooltip.
    layers.push({
      transform: [{ pivot: seriesField, value: yField, groupby: [xField] }],
      params: [hoverParam],
      mark: { type: 'rule', color: palette().inkMuted, strokeWidth: 1, strokeDash: [3, 3] },
      encoding: {
        x: enc.x,
        opacity: { condition: { value: 0.8, param: 'hover', empty: false }, value: 0 },
        tooltip: tipArray,
      },
    });
  } else if (xField) {
    // No series names to pivot on — fall back to a single nearest-point tooltip.
    layers.push({
      params: [
        {
          name: 'hover',
          select: { type: 'point', fields: [xField], nearest: true, on: 'pointerover', clear: 'pointerout' },
        },
      ],
      mark: { type: 'point', size: 200, opacity: 0 },
      encoding: { ...baseEnc, tooltip },
    });
    layers.push({
      transform: [{ filter: { param: 'hover', empty: false } }],
      mark: { type: 'rule', color: palette().inkMuted, strokeWidth: 1, strokeDash: [3, 3] },
      encoding: { x: enc.x },
    });
    layers.push({
      transform: [{ filter: { param: 'hover', empty: false } }],
      mark: { type: 'point', filled: true, size: 110, stroke: cssBackground(), strokeWidth: 2 },
      encoding: { ...baseEnc, tooltip },
    });
  }

  // Label each series at its final x so the lines are identifiable IN PLACE (a phone-friendly
  // read) rather than via a color legend. joinaggregate max → robust to row order; mirrors the
  // bump/slope end-of-line labelers. The label inherits the series color via baseEnc.
  // Two layers: a background-colored halo (bottom) + the colored foreground text (top) so
  // overlapping end labels remain legible when two series end at nearly the same y value.
  if (hasEndLabels) {
    const endLabelTransform = [
      { joinaggregate: [{ op: 'max', field: xField, as: '__maxX' }], groupby: [seriesField] },
      { filter: `datum[${JSON.stringify(xField)}] === datum.__maxX` },
    ];
    const endLabelEncoding = { ...baseEnc, text: { field: seriesField } };
    const bg = cssBackground();
    // Halo layer (rendered FIRST so it sits behind the foreground text).
    layers.push({
      transform: endLabelTransform,
      mark: {
        type: 'text',
        align: 'left',
        baseline: 'middle',
        dx: 8,
        font: '"Libre Franklin", system-ui, sans-serif',
        fontSize: 10.5,
        fontWeight: 600,
        fill: bg,
        stroke: bg,
        strokeWidth: 3,
      },
      encoding: endLabelEncoding,
    });
    // Foreground label layer on top — colored fill from baseEnc, unchanged.
    layers.push({
      transform: endLabelTransform,
      mark: {
        type: 'text',
        align: 'left',
        baseline: 'middle',
        dx: 8,
        font: '"Libre Franklin", system-ui, sans-serif',
        fontSize: 10.5,
        fontWeight: 600,
      },
      encoding: endLabelEncoding,
    });
  }

  const { mark: _m, encoding: _e, ...rest } = spec;
  return { ...rest, layer: layers };
}

// Multi-series BAR (grouped or stacked): palette colors + hover that dims the
// non-hovered bars. No value labels — they collide on grouped/stacked bars.
//
// Special case: normalize-stacked bars (stack:'normalize') carry a raw
// quantitative field whose values may be on any scale (0–1 OR 0–100).  Vega
// auto-formats a tooltip entry that still has stack:'normalize' as a percent of
// the RAW value, blowing up 0–100-scale data by ×100 (e.g. 43.53 → 4353%).
// Fix: compute the TRUE normalized fraction via a joinaggregate+calculate
// transform, then point the tooltip at that derived field with a clean '.1%'
// format — this is correct regardless of whether source values are fractions or
// percentages.
function enhanceMultiSeriesBar(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const markBase = typeof spec.mark === 'object' ? spec.mark : {};

  // Detect which positional channel is normalize-stacked.
  const xIsNorm = enc.x?.stack === 'normalize';
  const yIsNorm = enc.y?.stack === 'normalize';
  const isNormalize = xIsNorm || yIsNorm;

  let extraTransforms: AnyRec[] = [];
  let tooltip: AnyRec[];

  if (isNormalize && !enc.tooltip) {
    // The stacked channel is the quantitative one; the other is the category.
    const stackedCh: AnyRec = xIsNorm ? enc.x : enc.y;
    const categoryCh: AnyRec = xIsNorm ? enc.y : enc.x;
    const stackedField: string = stackedCh?.field ?? '';
    const categoryField: string = categoryCh?.field ?? '';

    if (stackedField && categoryField) {
      // Step 1: sum the stacked field over ALL series within each bar category
      //         (groupby ONLY the category, NOT the color/series field, so the
      //         total covers the whole bar rather than just one series slice).
      extraTransforms = [
        {
          joinaggregate: [{ op: 'sum', field: stackedField, as: '_stackTotal' }],
          groupby: [categoryField],
        },
        {
          calculate: 'datum[' + JSON.stringify(stackedField) + '] / datum._stackTotal',
          as: '_normShare',
        },
      ];

      // Step 2: build the tooltip — category first, share second, series last.
      const shareEntry: AnyRec = {
        field: '_normShare',
        type: 'quantitative',
        format: '.1%',
        title: stackedCh.title ?? humanizeField(stackedField),
      };
      const tipEntries: AnyRec[] = [];
      if (categoryCh?.field) {
        tipEntries.push({ ...categoryCh });
      }
      tipEntries.push(shareEntry);
      if (enc.color?.field) {
        tipEntries.push({ ...enc.color });
      }
      tooltip = tipEntries;
    } else {
      tooltip = defaultTooltip(enc);
    }
  } else {
    // Non-normalize: fall back to the default tooltip (or the author-supplied one).
    tooltip = enc.tooltip ?? defaultTooltip(enc);
  }

  const existingTransforms: AnyRec[] = Array.isArray(spec.transform) ? spec.transform : [];

  // Make stacked segments follow the legend (color/detail) sort order rather than
  // the alphabetical default.  A custom sequence CANNOT be expressed as
  // `order: {field, sort: [...array]}` — Vega-Lite compiles that to an invalid
  // Vega stack sort (`order: [[...names]]` where Vega expects 'ascending'), which
  // it silently ignores.  The reliable way is a NUMERIC rank: derive each row's
  // index in the sort array via `indexof`, then stack ascending by that rank.
  // Only for stacked bars (no xOffset/yOffset grouping).
  const isGrouped = enc.xOffset !== undefined || enc.yOffset !== undefined;
  let orderEnc: AnyRec | undefined = enc.order;
  const stackOrderTransforms: AnyRec[] = [];
  if (!isGrouped) {
    const seriesCh: AnyRec | undefined = enc.color ?? enc.detail;
    const seriesSort: unknown = seriesCh?.sort;
    const seriesField: string | undefined = seriesCh?.field;
    // Apply only when the series carries an explicit sort array, and the author
    // hasn't already pinned a stack order (an existing order.sort wins).
    const authorPinnedOrder = enc.order?.sort !== undefined;
    if (Array.isArray(seriesSort) && seriesSort.length > 0 && seriesField && !authorPinnedOrder) {
      stackOrderTransforms.push({
        calculate: `indexof(${JSON.stringify(seriesSort)}, datum[${JSON.stringify(seriesField)}])`,
        as: '_stackOrder',
      });
      orderEnc = { field: '_stackOrder', type: 'quantitative' };
    }
  }

  // For normalize-stacked bars, keep the stacked (0–100%) axis from overprinting at
  // the high end (90%/100%). The generic continuous-axis guard already bounds its
  // tickCount (and respects an author-supplied one), so here we only add a
  // belt-and-suspenders labelOverlap. Merge into any existing axis object so
  // author-supplied options (e.g. format:'%', tickCount) are preserved.
  let finalEnc = enc;
  if (isNormalize) {
    const stackedChKey = xIsNorm ? 'x' : 'y';
    const stackedCh: AnyRec = enc[stackedChKey] ?? {};
    const existingAxis: AnyRec = typeof stackedCh.axis === 'object' && stackedCh.axis !== null
      ? stackedCh.axis
      : {};
    const mergedAxis: AnyRec = {
      // belt-and-suspenders: Vega auto-hides residual collisions
      labelOverlap: true,
      // author-supplied values (and the generic guard's bounded tickCount) win
      ...existingAxis,
    };
    finalEnc = {
      ...enc,
      [stackedChKey]: { ...stackedCh, axis: mergedAxis },
    };
  }

  const allExtraTransforms = [...extraTransforms, ...stackOrderTransforms];
  return {
    ...spec,
    ...(allExtraTransforms.length > 0 ? { transform: [...allExtraTransforms, ...existingTransforms] } : {}),
    params: [{ name: 'barhover', select: { type: 'point', on: 'pointerover', clear: 'pointerout' } }],
    mark: { ...markBase, type: 'bar', cornerRadiusEnd: 2 },
    encoding: {
      ...finalEnc,
      ...(orderEnc !== undefined ? { order: orderEnc } : {}),
      opacity: { condition: { param: 'barhover', value: 1, empty: true }, value: 0.5 },
      tooltip,
    },
  };
}

// SCATTER (point/circle/square): styled points with a halo, a tooltip, and — when
// both axes are quantitative — a muted dashed linear regression trend line so the
// relationship between the two metrics reads at a glance.
function enhanceScatter(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const markBase = typeof spec.mark === 'object' ? spec.mark : {};
  const markName = typeof spec.mark === 'string' ? spec.mark : (spec.mark?.type ?? 'point');
  const color = enc.color?.field ? undefined : seriesColor(spec, palette().accent);
  const tooltip = enc.tooltip ?? defaultTooltip(enc);

  // A bubble's size channel maps value→AREA by default, which over a huge range
  // (e.g. population 1e5–1e9) crushes everything but the giants to identical dots —
  // the legend's 100k/1M/10M circles look the same. A sqrt scale + a generous,
  // non-zero range spreads the small end so sizes (and the legend) are decodable.
  const sizeEnc: AnyRec | undefined =
    enc.size?.field && enc.size.scale === undefined
      ? { ...enc.size, scale: { type: 'sqrt', range: [25, 550] } }
      : enc.size;
  const pointEnc: AnyRec = { ...enc, ...(sizeEnc ? { size: sizeEnc } : {}), tooltip };
  const pointLayer: AnyRec = {
    mark: {
      ...markBase,
      type: markName,
      filled: true,
      size: enc.size ? undefined : 90,
      opacity: 0.82,
      stroke: cssBackground(),
      strokeWidth: 0.6,
      ...(color ? { color } : {}),
    },
    encoding: pointEnc,
  };

  const layers: AnyRec[] = [pointLayer];

  const xField = enc.x?.field;
  const yField = enc.y?.field;
  const bothQuant = enc.x?.type === 'quantitative' && enc.y?.type === 'quantitative';
  if (xField && yField && bothQuant) {
    // The trend layer inherits the point layer's scales (incl. any log axis).
    // A linear OLS fit on raw values plotted on a log axis renders as a CURVE,
    // not a trend line. Match the regression method to the axis scale(s) so the
    // fitted relationship is STRAIGHT on the rendered axes.
    const logX = enc.x?.scale?.type === 'log';
    const logY = enc.y?.scale?.type === 'log';
    const method = logX && logY ? 'pow' : logX ? 'log' : logY ? 'exp' : 'linear';
    layers.unshift({
      transform: [{ regression: yField, on: xField, method }],
      mark: { type: 'line', color: palette().inkMuted, strokeWidth: 1.5, strokeDash: [4, 3], opacity: 0.8 },
      encoding: {
        x: { field: xField, type: 'quantitative' },
        y: { field: yField, type: 'quantitative' },
      },
    });
  }

  const { mark: _m, encoding: _e, ...rest } = spec;
  // A scatter at Vega's default 200px height reads as cramped, especially beside
  // a stat callout. Give it a comfortable default when the agent didn't set one.
  if (rest.height === undefined) rest.height = 340;
  return { ...rest, layer: layers };
}

// STRIP / BEESWARM: a point chart with ONE categorical axis and one quantitative
// axis — "every entity is a dot" along the value axis, grouped by category. The
// give-away of a distribution view, but raw points pile onto the category line.
// We add the canonical Vega-Lite gaussian-jitter (Box–Muller in a calculate) and
// spread the dots along the categorical band via x/yOffset, so the shape of the
// distribution emerges. Distinct from a metric-space scatter (both axes quant).
function isStripPlot(spec: AnyRec): boolean {
  const enc: AnyRec = spec.encoding ?? {};
  const xCat = enc.x?.type === 'nominal' || enc.x?.type === 'ordinal';
  const yCat = enc.y?.type === 'nominal' || enc.y?.type === 'ordinal';
  const xQ = enc.x?.type === 'quantitative';
  const yQ = enc.y?.type === 'quantitative';
  return (xCat && yQ) || (yCat && xQ);
}

function enhanceStrip(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const markBase = typeof spec.mark === 'object' ? spec.mark : {};
  const markName = typeof spec.mark === 'string' ? spec.mark : (spec.mark?.type ?? 'circle');
  const tooltip = enc.tooltip ?? defaultTooltip(enc);
  const color = enc.color?.field ? undefined : seriesColor(spec, palette().accent);

  // Jitter ALONG the categorical band (offset on the categorical channel).
  const catIsX = enc.x?.type === 'nominal' || enc.x?.type === 'ordinal';
  const offsetChannel = catIsX ? 'xOffset' : 'yOffset';
  const jitter = { calculate: 'sqrt(-2*log(random()))*cos(2*PI*random())', as: '__jitter' };
  const transform = [...(Array.isArray(spec.transform) ? spec.transform : []), jitter];

  // Like a box plot, a strip shows spread — drop the forced zero baseline on the
  // value (quantitative) axis so the clusters fill the space.
  const valueCh = catIsX ? 'y' : 'x';
  const encoding: AnyRec = { ...enc, [offsetChannel]: { field: '__jitter', type: 'quantitative' }, tooltip };
  if (enc[valueCh] && enc[valueCh].scale === undefined) {
    encoding[valueCh] = { ...enc[valueCh], scale: { zero: false } };
  }

  const { mark: _m, encoding: _e, transform: _t, ...rest } = spec;
  return {
    ...rest,
    transform,
    mark: {
      ...markBase,
      type: markName === 'point' || markName === 'square' ? markName : 'circle',
      filled: true,
      size: enc.size ? undefined : 55,
      opacity: 0.7,
      stroke: cssBackground(),
      strokeWidth: 0.4,
      ...(color ? { color } : {}),
    },
    encoding,
  };
}

// BOX PLOT (mark:"boxplot"): a native Vega-Lite composite mark that computes the
// quartiles from raw rows — the platform's first true DISTRIBUTION view ("the mean
// is a lie"). We only theme its sub-marks for the dark scheme: a soft accent box,
// a bright median, muted whiskers/ticks, and small muted outliers. When the agent
// encodes `color` (grouped boxes), the box fill is left to the color scale.
function enhanceBoxplot(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const markBase = typeof spec.mark === 'object' ? spec.mark : {};
  const p = palette();
  const hasColor = !!enc.color?.field;

  const mark: AnyRec = {
    ...markBase,
    type: 'boxplot',
    size: markBase.size ?? 28,
    median: { color: p.ink, strokeWidth: 2, ...(markBase.median ?? {}) },
    rule: { color: p.inkMuted, ...(markBase.rule ?? {}) },
    ticks: { color: p.inkMuted, ...(markBase.ticks ?? {}) },
    outliers: { color: p.inkMuted, size: 16, opacity: 0.6, ...(markBase.outliers ?? {}) },
    box: hasColor
      ? { stroke: p.inkMuted, strokeWidth: 0.5, ...(markBase.box ?? {}) }
      : { fill: p.accent, fillOpacity: 0.5, stroke: p.accent, strokeWidth: 1, ...(markBase.box ?? {}) },
  };

  // A box plot shows SPREAD, not magnitude-from-zero — a forced zero baseline
  // crushes the boxes into a sliver. Drop it on the value (quantitative) axis when
  // the agent didn't set a scale.
  const valueCh = enc.y?.type === 'quantitative' ? 'y' : enc.x?.type === 'quantitative' ? 'x' : null;
  let encoding = enc;
  if (valueCh && enc[valueCh].scale === undefined) {
    encoding = { ...enc, [valueCh]: { ...enc[valueCh], scale: { zero: false } } };
  }

  return { ...spec, mark, encoding };
}

// HEATMAP (rect): give a quantitative color channel a perceptual sequential
// scheme if the agent didn't specify one, and add a hover stroke for the cell.
function enhanceHeatmap(spec: AnyRec): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const markBase = typeof spec.mark === 'object' ? spec.mark : {};
  const tooltip = enc.tooltip ?? defaultTooltip(enc);

  const color = { ...(enc.color ?? {}) };
  if (color.field && color.type === 'quantitative' && !color.scale) {
    color.scale = { scheme: 'viridis' };
  }

  return {
    ...spec,
    params: [{ name: 'cellhover', select: { type: 'point', on: 'pointerover', clear: 'pointerout' } }],
    mark: { ...markBase, type: 'rect', cornerRadius: 2 },
    encoding: {
      ...enc,
      color,
      tooltip,
      stroke: { condition: { param: 'cellhover', empty: false, value: palette().ink }, value: 'transparent' },
      strokeWidth: { condition: { param: 'cellhover', empty: false, value: 1.5 }, value: 0 },
    },
  };
}

// CHOROPLETH (geoshape): a map. Unlike every other chart here, its top-level
// `data` is the GEOMETRY (a topojson URL) and the sourced rows arrive via a
// lookup transform — see Chart.tsx and usesGeoshape. This enhancer only styles:
// it gives a quantitative color channel a sequential scheme, draws hairline
// region borders, adds a hover emphasis, and guarantees the map has a height
// (a geoshape with no height collapses, since width is responsive).
// A muted slate for regions with no value — clearly LAND (lighter than the dark
// ocean/background) but receding next to the colored, data-bearing regions.
const NO_DATA_FILL = '#39414f';

// Fallback height for an UNKNOWN geometry (one not in the registry). A known
// geometry's height comes from its registry entry's defaultHeight. A full-width
// world map is ~2:1, so ~360px tall avoids the large vertical dead-band a taller
// box leaves (the projection fits to width, then centers). The zoomed single-
// state height comes from the registry (SINGLE_STATE_HEIGHT).
const FALLBACK_HEIGHT = 360;

// singleStateCountyFips decides whether this is a single-state COUNTY choropleth
// and, if so, returns the 2-digit state FIPS prefix to zoom to; else undefined.
// Conservative by design: world maps, multi-state county maps, non-county
// geometries, missing rows, and dirty join keys all return undefined so the
// existing whole-US/world path is never perturbed.
function singleStateCountyFips(spec: AnyRec, rows?: AnyRec[]): string | undefined {
  // EXPLICIT override wins: the agent can pin a state via spec.singleStateFips.
  const explicit = spec?.singleStateFips;
  if (typeof explicit === 'string' && /^\d{2}$/.test(explicit)) return explicit;

  // AUTO-DETECT only for a geometry whose registry entry opts into single-state
  // zoom (today: us-atlas counties). The registry is the single source of truth
  // for which geometries support this, replacing the old url/feature sniff.
  if (!matchGeometry(spec)?.singleStateZoom) return undefined;

  // The dataset's join key is named in the lookup transform's from.key.
  const transforms: AnyRec[] = Array.isArray(spec?.transform) ? spec.transform : [];
  const lookup = transforms.find(t => t && typeof t.lookup !== 'undefined' && t.from)?.from;
  const key: unknown = lookup?.key;
  if (typeof key !== 'string' || !key) return undefined;

  if (!Array.isArray(rows) || rows.length === 0) return undefined;

  // Every non-null join value must be a clean 5-digit FIPS sharing one prefix.
  let prefix: string | undefined;
  for (const row of rows) {
    const v = row?.[key];
    if (v === null || v === undefined) continue;
    const s = String(v);
    if (!/^\d{5}$/.test(s)) return undefined; // dirty key ⇒ bail
    const p = s.slice(0, 2);
    if (prefix === undefined) prefix = p;
    else if (prefix !== p) return undefined; // multi-state ⇒ bail
  }
  return prefix;
}

function enhanceGeoshape(spec: AnyRec, rows?: AnyRec[]): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const markBase = typeof spec.mark === 'object' ? spec.mark : {};
  const tooltip = enc.tooltip ?? [enc.color, enc.detail].filter(Boolean);
  const bg = cssBackground();

  const color = { ...(enc.color ?? {}) };
  if (color.field && color.type === 'quantitative' && !color.scale) {
    color.scale = { scheme: 'yelloworangered' };
  }

  // The values arrive via a lookup against the FULL geometry, so any country
  // absent from the dataset gets an undefined value and would render as a hole —
  // looks like missing land. Draw the whole geometry in a flat "no data" gray
  // FIRST, then the choropleth on top with only the matched regions (filter out
  // the unmatched lookups). Gaps then read as grey land, not missing land.
  const colorField: string | undefined = enc.color?.field;
  // Strip the custom singleStateFips flag out of `rest` so it never leaks into
  // the emitted Vega-Lite spec.
  const { mark: _m, encoding: _e, transform, singleStateFips: _ssf, ...rest } = spec;
  const transforms: AnyRec[] = Array.isArray(transform) ? transform : [];
  const dataTransforms = colorField
    ? [...transforms, { filter: `isValid(datum[${JSON.stringify(colorField)}])` }]
    : transforms;

  // Registry entry for this geometry (undefined if unknown) drives the default
  // projection, default height, and single-state-zoom gating.
  const geometry = matchGeometry(spec);

  // Single-state county detection. When set, the full-US geometry would render
  // the chosen state's counties as a postage stamp inside a grey nationwide map
  // (albersUsa fits the whole US, and the base layer floods every county). Fix:
  // filter the base layer to this state's counties and zoom the projection.
  const stateFips = singleStateCountyFips(spec, rows);

  const baseLayer: AnyRec = {
    // No transform → every country in the geometry, painted "no data" gray.
    // For a single state, keep ONLY that state's counties: a county FIPS is
    // SSCCC, so floor(id / 1000) is the 2-digit state code — and the divide
    // works whether the geometry id is the string "06037" or the number 6037.
    ...(stateFips
      ? { transform: [{ filter: `floor(datum.id / 1000) === ${parseInt(stateFips, 10)}` }] }
      : {}),
    mark: { ...markBase, type: 'geoshape', fill: NO_DATA_FILL, stroke: bg, strokeWidth: 0.5 },
  };
  const dataLayer: AnyRec = {
    ...(dataTransforms.length ? { transform: dataTransforms } : {}),
    params: [{ name: 'geohover', select: { type: 'point', on: 'pointerover', clear: 'pointerout' } }],
    mark: { ...markBase, type: 'geoshape' },
    encoding: {
      ...enc,
      color,
      tooltip,
      // Hairline borders between regions; thicken + darken the hovered one.
      stroke: { condition: { param: 'geohover', empty: false, value: palette().ink }, value: bg },
      strokeWidth: { condition: { param: 'geohover', empty: false, value: 1.4 }, value: 0.5 },
    },
  };

  // Projection: when the agent set none, default to the registry's projection
  // for this geometry (equalEarth / albersUsa). For a single state, albersUsa is
  // a composite tuned to frame the whole US and WON'T zoom to a sub-region, so
  // swap to plain mercator (which auto-fits the filtered geometry). Only override
  // a single-state projection when it's absent or albersUsa — if the agent chose
  // a different fitting one, keep it.
  const existingProjection: AnyRec | undefined = rest.projection;
  let projection = existingProjection
    ?? (geometry ? { type: geometry.projection } : undefined);
  if (stateFips) {
    const projType = projection?.type;
    if (!projection || projType === 'albersUsa') {
      projection = { ...(projection ?? {}), type: 'mercator' };
    }
  }

  // Agent-set heights win. A known geometry uses its registry defaultHeight; a
  // zoomed single state gets the registry's taller SINGLE_STATE_HEIGHT; an
  // unknown geometry falls back to FALLBACK_HEIGHT.
  const baseHeight = geometry ? geometry.defaultHeight : FALLBACK_HEIGHT;

  return {
    ...rest,
    ...(projection !== undefined ? { projection } : {}),
    height: spec.height ?? (stateFips ? SINGLE_STATE_HEIGHT : baseHeight),
    layer: [baseLayer, dataLayer],
  };
}

// usesGeoshape reports whether a spec renders a map anywhere in its tree. Maps
// are wired differently from every other chart: their top-level `data` is the
// geometry, so Chart.tsx must NOT overwrite it with the dataset rows (those flow
// in through a lookup against the named `source` dataset instead).
export function usesGeoshape(spec: AnyRec): boolean {
  if (!spec || typeof spec !== 'object') return false;
  if (markType(spec) === 'geoshape') return true;
  for (const key of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
    const arr = (spec as AnyRec)[key];
    if (Array.isArray(arr) && arr.some(s => usesGeoshape(s))) return true;
  }
  if ((spec as AnyRec).spec && usesGeoshape((spec as AnyRec).spec)) return true;
  return false;
}

// Read the page surface color so hovered points get a clean halo ring.
export function cssBackground(): string {
  if (typeof window === 'undefined') return '#171b24';
  const v = getComputedStyle(document.documentElement)
    .getPropertyValue('--color-surface-card')
    .trim();
  return v || '#171b24';
}

// When `color` encodes the SAME field already shown by `x`, the facet `column`/
// `row`, or `detail`, the color legend is pure redundancy — it duplicates the
// axis/facet labels and, on a faceted view, often overflows and clips off the
// right edge. Drop the legend in that case (the colored marks still read).
function dropRedundantColorLegend(spec: AnyRec): AnyRec {
  const enc = spec?.encoding;
  const cf = enc?.color?.field;
  if (!cf || enc.color.legend === null) return spec;
  const dup =
    cf === enc.x?.field ||
    cf === enc.column?.field ||
    cf === enc.row?.field ||
    cf === enc.detail?.field;
  if (!dup) return spec;
  return { ...spec, encoding: { ...enc, color: { ...enc.color, legend: null } } };
}

// Composite (layered/faceted/concat) specs skip the per-mark enhancers, so unless
// the agent hand-authored a tooltip their marks have NO hover feedback at all (the
// dumbbell rank chart was inert on hover). Give every leaf data-mark a default
// `tooltip: true` — Vega-Lite then surfaces that mark's encoded fields (including
// inherited top-level x/y) on hover. We never overwrite an existing tooltip, and
// skip purely decorative marks (text/rule).
const TOOLTIP_MARKS = new Set(['point', 'circle', 'square', 'bar', 'rect', 'area', 'line', 'tick', 'arc']);

// Layered / hand-authored line charts (e.g. a raw series under a trend line) skip
// the single-line enhancer, so they ship with no nearest-x hover — you'd have to
// land exactly on a vertex. Append the same x-only crosshair + tooltip, keyed on
// the primary data line. Leaves an already-interactive spec (any param) untouched,
// and returns the spec unchanged when no plain data line is present.
function addLayeredLineHover(spec: AnyRec, rows?: AnyRec[]): AnyRec {
  const layers: AnyRec[] = Array.isArray(spec.layer) ? spec.layer : [];
  if (layers.length === 0) return spec;
  const hasParam =
    (Array.isArray(spec.params) && spec.params.length > 0) ||
    layers.some(l => l && Array.isArray((l as AnyRec).params) && (l as AnyRec).params.length > 0);
  if (hasParam) return spec; // already interactive — don't double-bind a hover
  // Primary data line: a line mark with BOTH x and y field encodings (skips a
  // threshold rule or a regression line whose y is a bare datum).
  let primary: AnyRec | undefined;
  for (const l of layers) {
    if (markType(l) !== 'line') continue;
    const e = (l as AnyRec).encoding as AnyRec | undefined;
    if (e?.x?.field && e?.y?.field) {
      primary = l;
      break;
    }
  }
  if (!primary) return spec;
  const e = primary.encoding as AnyRec;
  const xTip = isYearLikeChannel(e.x, rows) ? { ...e.x, format: 'd' } : e.x;
  const tooltip = [xTip, e.y].filter(Boolean);
  const color = seriesColor(primary, palette().accent);
  return { ...spec, layer: [...layers, ...lineHoverLayers(e.x, e.y, tooltip, color, 110)] };
}

function addLayerTooltips(spec: AnyRec): AnyRec {
  if (!spec || typeof spec !== 'object') return spec;
  let next = spec;
  if (spec.mark && spec.encoding) {
    const mt = markType(spec);
    const markIsObj = typeof spec.mark === 'object';
    const hasTooltip =
      spec.encoding.tooltip !== undefined || (markIsObj && spec.mark.tooltip !== undefined);
    if (mt && TOOLTIP_MARKS.has(mt) && !hasTooltip) {
      const markObj = markIsObj ? { ...spec.mark } : { type: spec.mark };
      markObj.tooltip = true;
      next = { ...spec, mark: markObj };
    }
  }
  for (const key of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
    const arr = (next as AnyRec)[key];
    if (Array.isArray(arr)) next = { ...next, [key]: arr.map(addLayerTooltips) };
  }
  if ((next as AnyRec).spec) next = { ...next, spec: addLayerTooltips((next as AnyRec).spec) };
  return next;
}

// Tooltips show a field's `title` if set, else its raw name — so a title-less
// snake_case column renders as an ugly "MEAN_LIFE_EXPECTANCY" key (and, with no
// spaces to wrap on, gets clipped). Humanize any tooltip field that lacks a title.
// Recurses through layered/faceted/concat subtrees so it reaches composite specs
// (faceted views skip the per-mark enhancers entirely).
// Common domain acronyms that should keep their casing instead of being
// title-cased into "Cpi"/"Gdp". Keyed by lowercase token.
const ACRONYMS: Record<string, string> = {
  cpi: 'CPI', ppi: 'PPI', pce: 'PCE', gdp: 'GDP', gni: 'GNI', gnp: 'GNP',
  yoy: 'YoY', mom: 'MoM', qoq: 'QoQ', saar: 'SAAR', sa: 'SA',
  us: 'US', usa: 'USA', uk: 'UK', eu: 'EU', oecd: 'OECD',
  fred: 'FRED', bls: 'BLS', eia: 'EIA', bea: 'BEA', imf: 'IMF',
  vix: 'VIX', etf: 'ETF', ipo: 'IPO', roe: 'ROE', roi: 'ROI', pe: 'P/E',
  co2: 'CO₂', usd: 'USD', eur: 'EUR', fx: 'FX',
  // Climate / earth-science acronyms (seasons, indices, station measures).
  djf: 'DJF', mam: 'MAM', jja: 'JJA', son: 'SON', swe: 'SWE', doy: 'DOY',
  oni: 'ONI', pdo: 'PDO', enso: 'ENSO', nao: 'NAO', amo: 'AMO', ndvi: 'NDVI',
};

// Re-case recognized acronym tokens inside an otherwise hand-written title, without
// touching its structure or other words ("Djf temp f (within entity)" → "DJF temp f
// (within entity)"). Safe to run on a descriptive author title: only whole alnum
// tokens that exactly match a known acronym are swapped.
function recaseAcronyms(title: string): string {
  return title.replace(/[A-Za-z0-9]+/g, w => ACRONYMS[w.toLowerCase()] ?? w);
}

function humanizeField(name: string): string {
  const s = name.replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim();
  if (!s) return s;
  // Proper-case word by word: known acronyms keep their casing; the first word is
  // capitalized; later plain words stay lowercase (sentence case), so "cpi_yoy" →
  // "CPI YoY", "new_yoy" → "New YoY", "rel_price" → "Rel price".
  return s
    .split(' ')
    .map((w, i) => {
      const known = ACRONYMS[w.toLowerCase()];
      if (known) return known;
      return i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w;
    })
    .join(' ');
}

function titleTooltipEntry(t: AnyRec, unitOf?: UnitResolver, rows?: AnyRec[]): AnyRec {
  if (!t || typeof t !== 'object' || !t.field || t.aggregate) return t;
  let next = t;
  if (t.title === undefined) next = { ...next, title: humanizeField(String(t.field)) };
  // A year value must read "2026", never "2,026" — give it an integer format before
  // the unit logic can treat it as a large plain number.
  if (t.format === undefined && t.type === 'quantitative' &&
      isYearLikeChannel({ type: 'quantitative', field: t.field }, rows)) {
    return { ...next, format: 'd' };
  }
  // Route the hovered value through the central formatter (the `dataviz` custom
  // format type) so the tooltip reads in the SAME unit + precision as the badge —
  // and never inherits d3 `s`'s 6-sig-fig noise (127601 → "127,601", not
  // "127.601k"). Only when the author set neither a format nor a formatType.
  if (unitOf && t.format === undefined && t.formatType === undefined && t.type === 'quantitative') {
    const fragment = datavizFormat(unitOf(t.field));
    next = next === t ? { ...t, ...fragment } : { ...next, ...fragment };
  }
  return next;
}

function humanizeTooltips(spec: AnyRec, unitOf?: UnitResolver, rows?: AnyRec[]): AnyRec {
  if (!spec || typeof spec !== 'object') return spec;
  let next = spec;
  const tt = spec.encoding?.tooltip;
  if (tt !== undefined) {
    const titled = Array.isArray(tt)
      ? tt.map(e => titleTooltipEntry(e, unitOf, rows))
      : titleTooltipEntry(tt, unitOf, rows);
    next = { ...spec, encoding: { ...spec.encoding, tooltip: titled } };
  }
  for (const key of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
    const arr = (next as AnyRec)[key];
    if (Array.isArray(arr)) next = { ...next, [key]: arr.map(s => humanizeTooltips(s, unitOf, rows)) };
  }
  if ((next as AnyRec).spec) next = { ...next, spec: humanizeTooltips((next as AnyRec).spec, unitOf, rows) };
  return next;
}

// 1-D DISTRIBUTION HISTOGRAM. A `tick` (or bare 1-D point) strip with a single
// quantitative axis and no companion axis is the classic "rug" smear: thousands
// of overlapping ticks on a ~20px line, with no readable shape and no sense of
// where a marked value sits. Convert such a strip into a binned histogram (count
// per bin) so the distribution's shape — and any reference rule layered over it
// (e.g. an observed value) — becomes legible. Only fires with enough rows to
// warrant binning, so a deliberate small-N rug is left alone. Preserves the value
// axis (title/format) and any layered reference rule, whose `datum` maps onto the
// shared, now-binned x scale.
const STRIP_HISTOGRAM_MIN_ROWS = 30;
const STRIP_HISTOGRAM_HEIGHT = 220;

// A channel is "blank" — i.e. carries no data — when it has no field, datum, or
// aggregate. Agents sometimes add one to a 1-D strip purely to suppress an axis
// title (`y: {title: ""}`); it positions nothing, so the strip is still 1-D (and
// a tick with such an empty quantitative companion renders NOTHING at all).
function isBlankChannel(ch: AnyRec | undefined): boolean {
  if (ch === undefined || ch === null) return true;
  if (typeof ch !== 'object') return false;
  return ch.field === undefined && ch.datum === undefined && ch.aggregate === undefined;
}

// Returns the lone quantitative positional channel of a 1-D strip ('x' or 'y'),
// or null if the spec isn't a single-axis tick/point distribution strip.
function oneDStripChannel(spec: AnyRec): 'x' | 'y' | null {
  const mt = markType(spec);
  if (mt !== 'tick' && mt !== 'point' && mt !== 'circle' && mt !== 'square') return null;
  const enc: AnyRec | undefined = spec.encoding;
  if (!enc) return null;
  // A series/size channel means it's a richer view (beeswarm, bubble) — leave it.
  if (enc.color?.field || enc.detail?.field || enc.size?.field) return null;
  const xQ = enc.x?.type === 'quantitative' && typeof enc.x?.field === 'string';
  const yQ = enc.y?.type === 'quantitative' && typeof enc.y?.field === 'string';
  // Exactly one quantitative positional field, the companion axis blank/absent.
  if (xQ && isBlankChannel(enc.y)) return 'x';
  if (yQ && isBlankChannel(enc.x)) return 'y';
  return null;
}

// A binned axis labels every bin boundary by default and IGNORES tickCount; over
// a wide domain (e.g. -20%…+50% in ~2% bins) that's 35+ labels that overprint.
// labelOverlap can't be relied on (it measures an unsettled container width), so
// we pin explicit, evenly-spaced "nice" tick values computed from the data extent.
const HISTOGRAM_TARGET_TICKS = 8;

// A "nice" step (1/2/5 × 10ⁿ) close to raw, for round axis ticks.
function niceStep(raw: number): number {
  if (!(raw > 0)) return raw;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag; // in [1, 10)
  const nice = norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10;
  return nice * mag;
}

// Evenly-spaced round tick values spanning the field's data extent (~8 of them).
function niceTickValues(rows: AnyRec[] | undefined, field: unknown): number[] | undefined {
  if (!rows || typeof field !== 'string') return undefined;
  let min = Infinity;
  let max = -Infinity;
  for (const r of rows) {
    const v = r?.[field];
    if (typeof v === 'number' && Number.isFinite(v)) {
      if (v < min) min = v;
      if (v > max) max = v;
    }
  }
  if (!(max > min)) return undefined;
  const step = niceStep((max - min) / HISTOGRAM_TARGET_TICKS);
  if (!(step > 0)) return undefined;
  const out: number[] = [];
  const start = Math.ceil(min / step) * step;
  for (let i = 0; i < 60; i++) {
    const t = start + i * step;
    if (t > max + step * 1e-9) break;
    out.push(Math.round(t / step) * step); // snap off float drift
  }
  return out.length >= 2 ? out : undefined;
}

function histogramifyStrip(spec: AnyRec, ch: 'x' | 'y', rows?: AnyRec[]): AnyRec {
  const enc: AnyRec = spec.encoding ?? {};
  const valueCh: AnyRec = enc[ch] ?? {};
  const countCh: 'x' | 'y' = ch === 'x' ? 'y' : 'x';
  const markBase = typeof spec.mark === 'object' ? spec.mark : {};
  const valueAxis: AnyRec = { ...(valueCh.axis ?? {}) };
  // A binned axis labels every bin boundary and IGNORES tickCount, so explicit
  // `values` are the only reliable label control. Pin them from the data extent and
  // drop any tickCount the generic continuous-axis guard stamped upstream (it would
  // otherwise be inert noise and, before this, suppressed the values entirely).
  if (valueAxis.values === undefined) {
    const ticks = niceTickValues(rows, valueCh.field);
    if (ticks) {
      valueAxis.values = ticks;
      delete valueAxis.tickCount;
    }
  }
  const binnedValue = { ...valueCh, bin: valueCh.bin ?? { maxbins: 40 }, axis: valueAxis };
  // A real tooltip array (the bin range + the count) so hovering a bar pops up the
  // numbers. NB: `tooltip` must live on the mark or be a valid field def here — a
  // bare `tooltip: true` in ENCODING is invalid and silently shows nothing.
  const valueTitle =
    valueCh.title ?? (typeof valueCh.field === 'string' ? humanizeField(valueCh.field) : undefined);
  const autoTooltip: AnyRec[] = [
    {
      field: valueCh.field,
      bin: binnedValue.bin,
      type: 'quantitative',
      title: valueTitle,
      ...(valueAxis.format ? { format: valueAxis.format } : {}),
    },
    { aggregate: 'count', type: 'quantitative', title: 'Count' },
  ];
  return {
    ...spec,
    params: [{ name: 'binhover', select: { type: 'point', on: 'pointerover', clear: 'pointerout' } }],
    mark: { ...markBase, type: 'bar', color: palette().accent, cornerRadiusEnd: 1 },
    encoding: {
      ...enc,
      [ch]: binnedValue,
      [countCh]: { aggregate: 'count', type: 'quantitative', title: 'Count' },
      opacity: { condition: { param: 'binhover', value: 1, empty: true }, value: 0.6 },
      tooltip: enc.tooltip ?? autoTooltip,
    },
  };
}

// Walk a spec tree (top-level bare strip, or a layer/concat leaf) converting any
// 1-D distribution strip into a histogram. Returns the same reference when nothing
// changed, so callers can cheaply detect whether a conversion happened.
function binDistributionStrips(spec: AnyRec, rows?: AnyRec[]): AnyRec {
  if (!spec || typeof spec !== 'object') return spec;
  const enoughRows = !!rows && rows.length >= STRIP_HISTOGRAM_MIN_ROWS;
  let next = spec;
  if (enoughRows) {
    const ch = oneDStripChannel(next);
    if (ch) next = histogramifyStrip(next, ch, rows);
  }
  for (const key of ['layer', 'concat', 'hconcat', 'vconcat'] as const) {
    const arr = (next as AnyRec)[key];
    if (Array.isArray(arr)) {
      const mapped = arr.map(s => binDistributionStrips(s, rows));
      if (mapped.some((s, i) => s !== arr[i])) next = { ...next, [key]: mapped };
    }
  }
  if ((next as AnyRec).spec) {
    const inner = binDistributionStrips((next as AnyRec).spec, rows);
    if (inner !== (next as AnyRec).spec) next = { ...next, spec: inner };
  }
  return next;
}

// A bare reference rule (mark:'rule', one axis is a datum, no field) layered over
// the new histogram is the "you are here" marker for the observed value. As the
// agent ships it — a bold, solid, full-height firebrick line — it reads like a
// stray artifact, especially when the marked value is an extreme sitting alone
// past the last bar. Refine it into a clear annotation: a thinner dashed line
// plus a small value label at the top, positioned to stay inside the plot. The
// label is formatted in the value field's UNIT (via the central formatter), so it
// reads exactly like the StatsBadge beside it — "45.2%", "0.42", "$3.40".
function refineHistogramRules(spec: AnyRec, rows?: AnyRec[], unitOf?: UnitResolver): AnyRec {
  const layers: AnyRec[] = Array.isArray(spec.layer) ? spec.layer : [];
  if (!layers.length) return spec;

  // Learn the histogram's value channel (the binned one).
  let axisCh: 'x' | 'y' | null = null;
  let valueField: string | undefined;
  for (const l of layers) {
    if (markType(l) !== 'bar' || !l.encoding) continue;
    for (const ch of ['x', 'y'] as const) {
      const c = l.encoding[ch];
      if (c && typeof c === 'object' && c.bin) {
        axisCh = ch;
        valueField = typeof c.field === 'string' ? c.field : undefined;
      }
    }
  }
  if (!axisCh) return spec;
  const unitSpec = unitOf ? unitOf(valueField) : ({ kind: 'plain' } as UnitSpec);

  // Data extent of the marked axis → place the label so it doesn't spill past the
  // plot edge: anchor it inward when the rule sits near a boundary.
  let min = Infinity;
  let max = -Infinity;
  if (valueField && rows) {
    for (const r of rows) {
      const v = r?.[valueField];
      if (typeof v === 'number' && Number.isFinite(v)) {
        if (v < min) min = v;
        if (v > max) max = v;
      }
    }
  }
  const font = '"Libre Franklin", system-ui, sans-serif';
  const ch = axisCh;
  let changed = false;
  const out: AnyRec[] = [];
  for (const l of layers) {
    const datumCh = markType(l) === 'rule' && l.encoding ? (l.encoding[ch] as AnyRec | undefined) : undefined;
    const datum = datumCh?.datum;
    if (typeof datum !== 'number') {
      out.push(l);
      continue;
    }
    const baseMark = typeof l.mark === 'object' ? l.mark : {};
    const color = typeof baseMark.color === 'string' ? baseMark.color : '#e0524d';
    // Softer dashed reference line (rule width is `size`).
    out.push({ ...l, mark: { ...baseMark, type: 'rule', color, size: 1.5, strokeDash: [4, 3], opacity: 0.9 } });
    // Label at the top, set BESIDE the rule (never centered on it, so the dashed
    // line doesn't strike through the text); flip to the left side near the right
    // edge so it never spills out of the plot.
    const frac = max > min ? (datum - min) / (max - min) : 0.5;
    const nearRight = frac > 0.82;
    const align = nearRight ? 'right' : 'left';
    const dx = nearRight ? -5 : 5;
    out.push({
      mark: { type: 'text', align, baseline: 'top', dx, dy: 1, fontSize: 11, fontWeight: 600, color, font },
      encoding: {
        [ch]: { datum, type: 'quantitative' },
        y: { value: 0 },
        text: { value: formatValue(datum, { unitSpec }) },
      },
    });
    changed = true;
  }
  return changed ? { ...spec, layer: out } : spec;
}

// Convert distribution strips and, when any conversion happened, give the chart a
// height (a tick strip has none, so the new histogram would otherwise collapse)
// and refine any reference rule into a labeled annotation.
function enhanceDistributionStrips(spec: AnyRec, rows?: AnyRec[], unitOf?: UnitResolver): AnyRec {
  const converted = binDistributionStrips(spec, rows);
  if (converted === spec) return converted;
  let out = converted;
  if ((out as AnyRec).height === undefined) out = { ...out, height: STRIP_HISTOGRAM_HEIGHT };
  out = refineHistogramRules(out, rows, unitOf);
  return out;
}

export function enhanceSpec(spec: VegaLiteSpec, rows?: AnyRec[], columns?: Column[]): VegaLiteSpec {
  // Resolve each field's unit once (backend column unit → inference → plain) and
  // share it across the core transforms and the final tooltip humanizer.
  const unitOf = buildUnitResolver(rows, columns);
  return humanizeTooltips(enhanceSpecCore(spec, rows, unitOf) as AnyRec, unitOf, rows) as VegaLiteSpec;
}

function enhanceSpecCore(spec: VegaLiteSpec, rows: AnyRec[] | undefined, unitOf: UnitResolver): VegaLiteSpec {
  // Guard: non-object specs (null, string, number, array) cannot be enhanced;
  // return a safe empty object so downstream renders show Vega's own error
  // rather than a JS crash that would blank the whole page.
  if (!spec || typeof spec !== 'object' || Array.isArray(spec)) {
    return {};
  }

  // Axis hygiene first, so it reaches BOTH the simple views we enhance below and
  // the hand-authored layered/faceted specs that pass straight through. Unit
  // hygiene (axis-title units + unit-derived formats) layers on right after.
  // Order: relabel segment/era legends BEFORE the generic legend-title humanizer in
  // applyUnitsInView, so the "Era" title it sets isn't mistaken for an author title.
  let responsive = applyUnitsInView(
    relabelSegmentLegends(tidyAxesInView(makeResponsive(spec as AnyRec), rows), rows),
    unitOf,
    rows,
  );

  // 1-D distribution strips (a `tick`/bare-point rug on a single quantitative
  // axis) smear into an unreadable line; convert them to a binned histogram so
  // the shape — and any reference rule layered over them — reads. Runs before the
  // composite/simple split so it covers both a layered (tick + rule) spec and a
  // bare strip. A bare strip becomes a finished histogram bar: return it directly
  // rather than re-running the bar enhancer (which would relayout for value labels
  // an aggregate-count bar can't place).
  const binned = enhanceDistributionStrips(responsive, rows, unitOf);
  if (binned !== responsive) {
    responsive = binned;
    if (isSimpleView(responsive)) return makeResponsive(addLayerTooltips(responsive));
  }

  // Composite (faceted/concat/repeat) views skip the per-mark enhancers, but a
  // redundant color legend on them is the most common clip — drop it here, and
  // give their otherwise-inert marks a default hover tooltip.
  if (!isSimpleView(responsive)) {
    // A layered line chart gets the nearest-x crosshair instead of per-mark
    // exact-hover tooltips; if we add it, skip addLayerTooltips so the two don't
    // fight over the same line marks.
    if (Array.isArray((responsive as AnyRec).layer)) {
      const hovered = addLayeredLineHover(responsive, rows);
      if (hovered !== responsive) return dropRedundantColorLegend(hovered);
    }
    return addLayerTooltips(dropRedundantColorLegend(responsive));
  }

  const mt = markType(responsive);
  const enc: AnyRec = (responsive as AnyRec).encoding ?? {};
  const series = hasSeries(enc);

  if (mt === 'line') {
    // Relationship-chart variants first (best-effort detection). A connected
    // scatterplot lives in metric-space (both axes quantitative, time-ordered);
    // a slope chart is a categorical two-period line per series. If neither
    // matches, fall back to the existing single/multi-series line handling.
    if (series && isBumpChart(responsive)) {
      return makeResponsive(enhanceBump(responsive));
    }
    if (isConnectedScatter(responsive)) {
      return makeResponsive(enhanceConnectedScatter(responsive));
    }
    if (series && isSlopeChart(responsive)) {
      return makeResponsive(enhanceSlopeChart(responsive));
    }
    return makeResponsive(series ? enhanceMultiSeriesLine(responsive, rows, unitOf) : enhanceLine(responsive, rows));
  }
  if (mt === 'area') {
    // Single-series area: keep the agent's gradient, add crosshair + tooltip on
    // hover (area marks otherwise have NO interaction at all). Multi-series areas
    // (stacked, with a color/detail series) pass through untouched.
    return makeResponsive(series ? responsive : enhanceArea(responsive));
  }
  if (mt === 'bar') {
    return makeResponsive(series ? enhanceMultiSeriesBar(responsive) : enhanceBar(responsive, rows, unitOf));
  }
  if (mt === 'point' || mt === 'circle' || mt === 'square') {
    // One categorical + one quantitative axis ⇒ a strip/beeswarm distribution;
    // both quantitative ⇒ an ordinary metric-space scatter.
    return makeResponsive(isStripPlot(responsive) ? enhanceStrip(responsive) : enhanceScatter(responsive));
  }
  if (mt === 'boxplot') {
    return makeResponsive(enhanceBoxplot(responsive));
  }
  if (mt === 'rect') {
    return makeResponsive(enhanceHeatmap(responsive));
  }
  if (mt === 'geoshape') {
    return makeResponsive(enhanceGeoshape(responsive, rows));
  }
  return responsive;
}
