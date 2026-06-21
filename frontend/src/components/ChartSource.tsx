import React, { useMemo, useState } from 'react';
import type { Dataset, SourceFingerprint, Visual } from '../types/story';
import { site } from '../content/site';

interface ChartSourceProps {
  visual: Visual;
  /** The dataset whose rows feed this chart (visual.dataset_id resolved). */
  dataset: Dataset;
  /** Every dataset in the story — needed to walk `derived_from` to root sources. */
  datasets: Dataset[];
}

function formatDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
}

// Deep-walk a Vega-Lite spec collecting every encoded `field` name. Computed
// transform outputs (not real dataset columns) are filtered out by the caller,
// which intersects against the dataset's actual columns.
function collectEncodedFields(node: unknown, acc: Set<string>): void {
  if (!node || typeof node !== 'object') return;
  if (Array.isArray(node)) {
    for (const n of node) collectEncodedFields(n, acc);
    return;
  }
  for (const [k, v] of Object.entries(node as Record<string, unknown>)) {
    if (k === 'field' && typeof v === 'string') acc.add(v);
    else collectEncodedFields(v, acc);
  }
}

// All ancestor datasets in the `derived_from` closure, roots-first, excluding the
// dataset itself. Cycles/missing ids are skipped defensively.
function ancestry(start: Dataset, byId: Record<string, Dataset>): Dataset[] {
  const seen = new Set<string>();
  const ordered: Dataset[] = [];
  const visit = (id: string): void => {
    if (seen.has(id)) return;
    seen.add(id);
    const ds = byId[id];
    if (!ds) return;
    for (const p of ds.derived_from ?? []) visit(p);
    ordered.push(ds);
  };
  for (const p of start.derived_from ?? []) visit(p);
  return ordered;
}

const Chip: React.FC<{ children: React.ReactNode; tone?: 'muted' | 'accent' }> = ({
  children,
  tone = 'muted',
}) => (
  <span
    className={
      tone === 'accent'
        ? 'rounded bg-accent/10 px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-accent'
        : 'rounded bg-surface-inset px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-ink-muted'
    }
  >
    {children}
  </span>
);

// Source bytes behind a chart: the dataset's own fingerprint (if it's a root) plus
// each root ancestor's, paired with the publisher for labelling. De-duplicated by
// digest so the same upstream payload never lists twice.
function sourceFingerprints(
  dataset: Dataset,
  roots: Dataset[],
): Array<{ publisher: string; fp: SourceFingerprint }> {
  const seen = new Set<string>();
  const out: Array<{ publisher: string; fp: SourceFingerprint }> = [];
  for (const d of [dataset, ...roots]) {
    if (d.source_fingerprint && !seen.has(d.source_fingerprint.digest)) {
      seen.add(d.source_fingerprint.digest);
      out.push({ publisher: d.publisher, fp: d.source_fingerprint });
    }
  }
  return out;
}

// One fingerprint row: algorithm + truncated digest + bytes (+ files + date) with a
// copy-the-full-digest affordance. Clipboard is guarded for non-secure contexts.
const FingerprintRow: React.FC<{ publisher: string; fp: SourceFingerprint }> = ({
  publisher,
  fp,
}) => {
  const [copied, setCopied] = useState(false);
  const copy = (): void => {
    void navigator.clipboard?.writeText(fp.digest).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    });
  };
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 leading-relaxed">
      <span className="font-semibold text-ink">{publisher}</span>
      <Chip>{site.provenance.fingerprintAlgo(fp.algorithm)}</Chip>
      <code className="rounded bg-surface-card px-1.5 py-0.5 text-[11px] tabular-nums text-ink-muted">
        {fp.digest.slice(0, 12)}…
      </code>
      <button
        type="button"
        onClick={copy}
        aria-label={site.provenance.copyDigestAriaLabel(publisher)}
        className="rounded border border-surface-border px-1.5 py-0.5 text-[10px] font-medium text-ink-muted transition-colors hover:border-accent/50 hover:text-accent"
      >
        {copied ? site.provenance.copied : 'Copy'}
      </button>
      <span className="tabular-nums text-ink-muted/70">
        {site.provenance.fingerprintBytes(fp.bytes.toLocaleString())}
        {fp.files ? ` · ${site.provenance.fingerprintFiles(fp.files.toLocaleString())}` : ''}
        {fp.retrieved_at ? ` · ${site.provenance.retrieved} ${formatDate(fp.retrieved_at)}` : ''}
      </span>
    </li>
  );
};

/**
 * Per-chart transparency footer. Always shows a compact sourcing strip (which
 * dataset, how many rows/columns, license, retrieval date, derived lineage) and
 * an expandable table of the EXACT rows × contributing columns that produced the
 * chart — so every number on the chart is auditable back to its source.
 */
export const ChartSource: React.FC<ChartSourceProps> = ({ visual, dataset, datasets }) => {
  const [open, setOpen] = useState(false);
  const byId = useMemo(() => Object.fromEntries(datasets.map(d => [d.id, d])), [datasets]);

  // Contributing columns: the builder's authoritative stamp if present, else the
  // real dataset columns the spec encodes. Kept in dataset-declared order, with
  // units carried along for the table header.
  const columns = useMemo(() => {
    const declared = dataset.columns;
    const declaredNames = declared.map(c => c.name);
    let used: string[];
    if (visual.provenance?.columns?.length) {
      used = visual.provenance.columns.filter(c => declaredNames.includes(c));
    } else {
      const acc = new Set<string>();
      collectEncodedFields(visual.vega_lite, acc);
      used = [...acc].filter(c => declaredNames.includes(c));
    }
    const ordered = used.length > 0 ? declaredNames.filter(c => used.includes(c)) : declaredNames;
    return ordered.map(name => declared.find(c => c.name === name)!);
  }, [visual.provenance, visual.vega_lite, dataset.columns]);

  const nRows = visual.provenance?.n ?? dataset.rows.length;
  const ancestors = useMemo(() => ancestry(dataset, byId), [dataset, byId]);
  const roots = ancestors.filter(d => (d.derived_from ?? []).length === 0);
  const isDerived = ancestors.length > 0;
  const fingerprints = useMemo(() => sourceFingerprints(dataset, roots), [dataset, roots]);

  return (
    <div className="mt-4 border-t border-surface-border pt-3 text-xs text-ink-muted">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1.5">
        <span className="font-semibold uppercase tracking-[0.16em] text-[10px] text-ink-muted/80">
          {site.provenance.source}
        </span>
        <a
          href={dataset.source_url}
          target="_blank"
          rel="noopener noreferrer"
          className="font-semibold text-accent decoration-accent/40 underline-offset-2 hover:text-accent-strong hover:underline"
        >
          {dataset.publisher}
        </a>
        <Chip>{dataset.license}</Chip>
        <span>
          {nRows.toLocaleString()} {nRows === 1 ? 'row' : 'rows'} · {columns.length}{' '}
          {columns.length === 1 ? 'column' : 'columns'}
        </span>
        <span>{site.provenance.retrieved} {formatDate(dataset.retrieved_at)}</span>
        {isDerived && roots.length > 0 && (
          <Chip tone="accent">
            {site.provenance.derived} · {roots.map(r => r.publisher).filter((v, i, a) => a.indexOf(v) === i).join(' + ')}
          </Chip>
        )}
        <button
          type="button"
          onClick={() => setOpen(o => !o)}
          aria-expanded={open}
          className="ml-auto rounded border border-surface-border px-2 py-0.5 font-medium text-ink-muted transition-colors hover:border-accent/50 hover:text-accent"
        >
          {open ? site.provenance.hideNumbers : site.provenance.viewNumbers}
        </button>
      </div>

      {open && (
        <div className="mt-3 space-y-4">
          {(dataset.methodology_note || ancestors.length > 0) && (
            <div className="rounded-lg bg-surface-inset/60 p-3">
              {dataset.methodology_note && (
                <p className="font-serif leading-relaxed text-ink-muted">
                  {dataset.methodology_note}
                </p>
              )}
              {ancestors.length > 0 && (
                <ul className="mt-2 space-y-1.5">
                  {ancestors.map(a => (
                    <li key={a.id} className="leading-relaxed">
                      <a
                        href={a.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="font-semibold text-accent underline-offset-2 hover:underline"
                      >
                        {a.publisher}
                      </a>
                      <span className="text-ink-muted/70"> · {a.license} · retrieved {formatDate(a.retrieved_at)}</span>
                      {a.methodology_note && (
                        <span className="text-ink-muted/70"> — {a.methodology_note}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {fingerprints.length > 0 && (
            <div className="rounded-lg bg-surface-inset/60 p-3">
              <p className="mb-2 font-semibold uppercase tracking-[0.16em] text-[10px] text-ink-muted/80">
                {site.provenance.sourceBytes}
              </p>
              <ul className="space-y-1.5">
                {fingerprints.map(({ publisher, fp }) => (
                  <FingerprintRow key={fp.digest} publisher={publisher} fp={fp} />
                ))}
              </ul>
            </div>
          )}

          <div className="max-h-80 overflow-auto rounded-lg border border-surface-border">
            <table className="w-full border-collapse text-left tabular-nums">
              <thead className="sticky top-0 bg-surface-card">
                <tr>
                  {columns.map(c => (
                    <th
                      key={c.name}
                      className="border-b border-surface-border px-3 py-2 font-semibold text-ink whitespace-nowrap"
                    >
                      {c.name}
                      {c.unit ? <span className="ml-1 font-normal text-ink-muted/70">({c.unit})</span> : null}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {dataset.rows.map((row, i) => (
                  <tr key={i} className="odd:bg-surface-inset/30">
                    {columns.map(c => (
                      <td
                        key={c.name}
                        className="border-b border-surface-border/60 px-3 py-1.5 text-ink-muted whitespace-nowrap"
                      >
                        {row[c.name] === null || row[c.name] === undefined ? '—' : String(row[c.name])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-ink-muted/70">
            {site.provenance.auditNote(
              `${nRows.toLocaleString()} ${nRows === 1 ? 'row' : 'rows'}`,
              roots.length > 0,
            )}{' '}
            {site.provenance.recomputedNote}
          </p>
        </div>
      )}
    </div>
  );
};
