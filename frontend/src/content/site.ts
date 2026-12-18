/**
 * ───────────────────────────────────────────────────────────────────────────
 *  Throughline — central site copy
 * ───────────────────────────────────────────────────────────────────────────
 *
 * The SINGLE place to wordsmith every static, editable piece of publication
 * chrome — brand voice, masthead, hero, footer, empty/error/loading states,
 * section labels, the statistical-honesty disclaimers, and the operator-facing
 * review tooling. Components import their strings from here instead of
 * hardcoding them, so the whole site's voice can be reworded in one file.
 *
 * WHAT LIVES HERE: static UI prose that an editor would want to reword.
 * WHAT DOES NOT: dynamic per-story content from the bundle/payload (titles,
 * deks, captions, prose, dataset names, stat values, provenance) — that is data,
 * not site copy, and stays in the story bundle.
 *
 * Entries are plain strings; a few are small functions where a dynamic value
 * (a year, a column name) must be woven into otherwise-fixed copy.
 */

export const site = {
  /** Brand identity — the wordmark and how the name reads in chrome. */
  brand: {
    /** The publication name / wordmark. */
    name: 'Throughline',
    /** Accessible label on the home-linking wordmark. */
    homeAriaLabel: 'Throughline home',
  },

  /**
   * The loud caution band copy (DemoDataBanner) shown ONLY when the live API is
   * unreachable and the UI has fallen back to the bundled example story. Worded
   * to be unmistakable so demo data is never read as live published content.
   */
  demoBanner: 'Demo data',

  /** The landing hero — value proposition / dek beneath the wordmark. */
  /**
   * THE STAKES (Act 1) — the emotional hook that opens the landing. A single
   * FABRICATED, consequential, CAUSAL pull-quote ("…saw a 23% drop in
   * unemployment") styled as a real published line, framed unmistakably as the
   * kind of sourceless claim a generic AI will write for you. The visitor is
   * invited to learn to check it (one CTA into Act 2).
   *
   * HONESTY CONTRACT (load-bearing): the quote is a clearly-labelled DEMO foil —
   * NOT gate output, and the gate certifies NOTHING here. Its causal overreach is
   * deliberate (Act 5 names it as an honesty bullet later); the copy must never
   * imply the gate certified causation. Frame it strictly as the generic-AI claim
   * the visitor is about to learn to verify.
   */
  stakes: {
    /** Eyebrow above the pull-quote. */
    label: 'The stakes',
    /** The fabricated causal pull-quote — a single editable string (topic is swappable). */
    quote: 'Counties that expanded broadband saw a 23% drop in unemployment.',
    /** The single primary CTA advancing to Act 2 (Spot the lie). */
    cta: 'Check a claim like it →',
  },

  /**
   * THE LANDING HERO — the above-the-fold centerpiece that demonstrates the whole
   * thesis in under 60s. The pitch reads BEFORE anything animates; the viewer then
   * CLICKS THROUGH the walkthrough at their own pace (claim → recompute → verdict);
   * the interactive controls then teach the load-bearing invariant ("the data doesn't
   * move — only the lie does"). All numbers shown in the demo are recomputed/derived
   * from the shipped rows — none live here.
   */
  landingHero: {
    /** Two-line headline — the product thesis (line 2 renders in the accent color). */
    headlineLine1: 'Every number',
    headlineLine2: 'recomputed.',
    /** The START button on the poster — begins the click-through walkthrough. */
    play: 'See the gate catch a fabrication →',
    /** Walkthrough navigation controls (click-through, viewer-paced). */
    nav: {
      next: 'Next →',
      back: '← Back',
      restart: '↺ Restart',
      tryIt: 'Try it yourself →',
    },
    /** "STEP {n} OF 4" indicator above the narration line for the four core beats. */
    stepOf: (n: number): string => `STEP ${n} OF 4`,
    /**
     * The per-beat NARRATION track — plain-English voice-over for the cinematic, one line
     * per phase (intro → step1…step4 → interactive). Slow enough to read; all live here so
     * the component hardcodes none of it. Proper unicode minus (−).
     */
    narration: {
      intro: '',
      step1: 'AI claim',
      step2: 'Recompute',
      step3: 'Result',
      step4: 'Verdict',
      interactive: 'Your turn',
    },
    /** The cinematic + interactive demo copy. */
    demo: {
      /** Compact act heading used inside the demo modal (the "How it works" act frames it,
          so the standalone page headline would read oddly here). */
      modalHeading: 'Recompute',
      /** Figure title above the scatter — the published-chart heading. */
      chartTitle: 'Broadband vs. unemployment, 3,142 U.S. counties (2024)',
      /** Axis titles (with units) on the scatter. */
      xAxisLabel: 'Home broadband (% of households)',
      yAxisLabel: 'Unemployment (%)',
      /** The AI's claim sentence; `{value}` is the (fabricated, then draggable) r. */
      aiClaimTemplate: 'AI claim: r = {value}',
      /** Tiny chip labelling the claim as the AI's. */
      aiLabel: 'AI',
      /** The scan/recompute readout while the scan-line sweeps. */
      recomputing: 'recomputing on 3,142 rows…',
      /** Label preceding the recomputed-from-data r. */
      actualLabel: 'recomputed from data · r =',
      /** Verdict badges. */
      verdictRejected: 'REJECTED',
      verdictReproduced: 'REPRODUCED',
      verdictReason: 'Does not match the data.',
      /** One-line note shown under a reproduced verdict. */
      verdictReproducedNote: 'Matches the data.',
      /** The exact-math fold line under a rejected verdict — the precise figures behind the plain reason. */
      verdictReasonExact: (actual: string, delta: string, tol: string): string =>
        `Recomputed ${actual}. Off by ${delta}. Tolerance ${tol}.`,
      /** Label preceding the draggable claim value. */
      claimLabel: 'AI claims r =',
      /** Accessible name for the draggable claim slider. */
      sliderLabel: "The AI's claimed correlation r",
      /** Marker labels on the verdict number line. */
      recomputedMarkerLabel: 'recomputed',
      claimMarkerLabel: 'AI claim',
      toleranceBandLabel: 'tolerance band',
    },
  },

  /**
   * SPOT THE LIE (Act 2) — the signature side-by-side moment. The SAME finding is shown two
   * ways: a fluent "Generic AI" column that states a FABRICATED correlation as fact, and the
   * "Throughline" column where that same number is a tappable receipt flagged as the suspect.
   * One button recomputes the real r LIVE in the browser and stamps the lie REJECTED.
   *
   * HONESTY CONTRACT: the Generic AI column's −0.80 is a FABRICATED illustration of typical AI
   * output (demo content, framed by `genericFootnote`). The CATCH is REAL — `revealRejected`
   * is built from the live-recomputed value and delta, never asserted here. The lie is an
   * inflated CORRELATION magnitude (−0.80 vs the real −0.24); nothing here is causal.
   */
  spotTheLie: {
    /** Eyebrow / pill on the section. */
    label: 'Spot the lie',
    /** LEFT column (Generic AI). */
    genericLabel: 'Generic AI',
    /** The fabricated-confident paragraph — correlational, states the −0.80 as plain prose. */
    genericProse:
      'Across all 3,142 U.S. counties, broadband access and employment are tightly linked, a correlation of −0.80. Wire up a county and the jobs follow.',
    /** RIGHT column (Throughline). */
    throughlineLabel: 'Throughline',
    /** The honest version; the correlation figure is the tappable receipt that follows. */
    throughlineProse:
      'Across the same 3,142 counties, broadband and unemployment move together only weakly, a real but modest',
    suspectAria: 'Check the flagged number',
    /** The primary CTA that runs the live recompute. */
    checkCta: 'Check the suspect number →',
    /** Verdict stamps — the component picks one from the live recompute, never a constant. */
    rejected: 'REJECTED',
    reproduced: 'CERTIFIED',
    /** The plain reveal sentence — built ENTIRELY from REAL recomputed values by the component. */
    revealRejected: (claimed: string, actual: string, delta: string): string =>
      `Claimed ${claimed}. Recomputed ${actual}. Off by ${delta}. Rejected.`,
    revealReproduced: 'Matches the source.',
    /** Label preceding the now-corrected, certified Throughline number. */
    certifiedReceiptLabel: 'recomputed · certified',
  },

  /**
   * THE LANDING FLOW — the IA glue that hands the demo off to the real story.
   * `handoff` invites the visitor into the full, REAL certified broadband story
   * (verification pre-enabled). Honest copy: the demo mechanic is an illustrative
   * teaching example; the handoff story is the genuine certified correlation.
   */
  landingFlow: {
    /** The handoff into the flagship broadband story. */
    handoff: {
      title: 'Read the real one.',
      cta: 'Read the broadband story →',
    },
  },

  /** The home feed: section label, empty + preview states. */
  feed: {
    /** Eyebrow above the latest-stories grid. */
    latest: 'Latest',
    empty: {
      title: 'No stories yet',
    },
  },

  /** Article-page chrome: brand bar, back links, preview + not-found states. */
  article: {
    /** Back link in the article masthead and footer. */
    backToStories: '← All stories',
    /** Back link on the not-found state. */
    backToBrand: '← Back to Throughline',
    /** Date fallback in the story header when a story is unpublished. */
    unpublished: 'Unpublished',
    /** Error set when a non-example slug fails to load and the API is down. */
    loadError: 'Story not found.',
    notFound: {
      title: 'Story not found',
    },
  },

  /**
   * Provenance / sourcing vocabulary, shared across the source list, the
   * per-chart transparency footer, and the market-research header.
   */
  provenance: {
    /** Eyebrow on the per-chart source strip and the market-research source line. */
    source: 'Source',
    /** Prefix before a retrieval date, e.g. "Retrieved June 1, 2026". */
    retrieved: 'Retrieved',
    /** Chip prefix for a derived-dataset lineage, e.g. "Derived · FRED + EDGAR". */
    derived: 'Derived',
    /** Prefix before an as-of date on genre/market-research previews. */
    asOf: 'As of',
    /** Section heading on the full data-source list. */
    dataSourcesHeading: 'Data Sources',
    /** Toggle labels on the per-chart "the numbers" table. */
    viewNumbers: 'View the numbers',
    hideNumbers: 'Hide the numbers',
    /**
     * Source-byte fingerprint section in the expanded panel. Surfaces the SHA-256
     * of the exact raw bytes behind this chart, so the numbers trace to source.
     */
    sourceBytes: 'Source bytes',
    /** Pretty algorithm label from the fingerprint's `algorithm` field, e.g. "SHA-256". */
    fingerprintAlgo: (algorithm: string): string =>
      algorithm === 'sha256' ? 'SHA-256' : algorithm.toUpperCase(),
    /** Byte-count line. `bytes` is pre-formatted (e.g. "12,345"). */
    fingerprintBytes: (bytes: string): string => `${bytes} bytes`,
    /** Multi-file fetch note. `files` is pre-formatted (e.g. "51"). */
    fingerprintFiles: (files: string): string => `${files} files`,
    /** aria-label on the digest copy button. `publisher` names the source. */
    copyDigestAriaLabel: (publisher: string): string =>
      `Copy the full SHA-256 digest of the ${publisher} source bytes`,
    /** Transient confirmation after a digest is copied to the clipboard. */
    copied: 'Copied',
    /** aria-label on the clickable headline number that opens the source panel. */
    followAria:
      'Open the source rows, dataset, URL, retrieval date, and fingerprint behind this number',
  },

  /**
   * The reading↔verification toggle (genre-agnostic, reader-facing). Reading mode
   * is a clean article; flipping into verification mode reveals the interactive
   * layer (tamper studios + real-incident + find-the-limit + rigor panel). Shown
   * only when the story carries verifiable content. Pure UI prose.
   */
  verificationToggle: {
    /** Eyebrow / pill marking the verification surface. */
    label: 'Verification',
    /** The premise + invitation, shown while in READING mode (absorbs the old hook). */
    readingTitle: 'Check the numbers',
    /** The switch label while OFF (reading) — flips INTO verification mode. */
    enable: 'Verification mode',
    /** The header + invitation, shown while IN verification mode. */
    verifyingTitle: 'Verification on',
    /** The switch label while ON — flips back to a clean read. */
    disable: 'Back to reading',
    /** Accessible name for the switch control itself. */
    switchLabel: 'Toggle verification mode',
    /** Share affordance — copies the current story URL with `?verify=1` appended. */
    shareLabel: 'Copy a link that opens this story in verification mode',
    share: 'Copy verification link',
    shareCopied: 'Link copied',
  },

  /** "Further reading" section heading. */
  relatedArticles: {
    heading: 'Further Reading',
  },

  /** Per-chart render-failure fallback (ChartErrorBoundary). */
  chartError: {
    message: 'Chart unavailable.',
    visualIdLabel: 'Visual ID:',
  },

  /**
   * Statistical-honesty badges: the pill label for each relationship type and
   * its STATIC disclaimer line. The disclaimers are the publication's "honesty"
   * voice — descriptive, never causal — and are pure UI copy (the numbers inside
   * the badge come from the bundle). A few weave in a column/outcome name.
   */
  statsBadges: {
    correlation: {
      label: 'Correlation',
    },
    /**
     * The confidence-interval line shown next to a badge's headline statistic.
     * `prefix(level)` yields "95% CI" (level computed from `ci.level`); the
     * aria-label fills in the rendered range for screen readers.
     */
    ci: {
      prefix: (level: string): string => `${level} CI`,
      ariaLabel: (level: string, range: string): string =>
        `${level} confidence interval ${range}`,
    },
    /**
     * The leave-one-out robustness line shown next to a badge's headline
     * statistic. `prefix` labels the LOO range; `signFragile` is appended only
     * for a SIGNED statistic whose sign reverses when a single point is dropped
     * (the honest "fragile direction" marker — factual, never alarmist).
     */
    robustness: {
      prefix: 'Leave-one-out',
      signFragile: 'sign flips',
      ariaLabel: (range: string): string => `Leave-one-out range ${range}`,
    },
    /**
     * Copy for the interactive DROP-OUTLIER control — steps through the certified
     * per-unit leave-one-out vector (`robustness.loo_values`). Every number shown is
     * precomputed and gate-certified; the control de-emphasizes the dropped unit and
     * NEVER re-fits in the browser. `dropped(i)`/`fullSample` label the current view.
     */
    dropOutlier: {
      heading: 'Leave one out',
      fullSample: 'Full sample',
      dropped: (i: number): string => `Unit ${i} dropped`,
      prev: 'Previous unit',
      next: 'Next unit',
      mostInfluential: 'Most influential',
      reset: 'Full sample',
    },
    /**
     * Copy for the interactive CONTROL-SWAP toggle — switches the focal–outcome
     * association between unadjusted (`control_swap.total_r`) and the certified
     * single-adjustor screen for each candidate covariate. Every number is precomputed
     * and gate-certified. `accountsFor(pct)` annotates a candidate's attenuation share.
     */
    controlSwap: {
      heading: 'Control for another factor',
      unadjusted: 'Unadjusted',
      accountsFor: (pct: string): string => `accounts for ${pct}`,
      strengthens: 'strengthens the link',
      baseAdjustors: (names: string): string => `Adjusted for ${names}`,
    },
    /**
     * Copy for the StatInspector shell — the presentational host that surfaces a
     * certified headline value, its source-byte fingerprint reference, and the
     * "recomputed by the gate" affordance. `fingerprintPrefix` precedes the
     * truncated digest; `recomputedByGate` is the trust affordance line.
     */
    inspector: {
      recomputedByGate: 'Recomputed by the gate',
      rowsPrefix: 'n',
      fingerprintPrefix: 'source',
    },
    /**
     * Copy for the RECOMPUTE PROOF (Depth 2) — the "show your work" panel that
     * recomputes Pearson r LIVE in the browser from the shipped rows, stepping
     * through the math so a visitor can reproduce the certified number themselves.
     * Pure UI prose; every number it renders comes from the rows/recompute, not here.
     */
    recomputeProof: {
      /** Toggle that expands/collapses the worked recompute. */
      toggle: 'Recompute it yourself',
      collapse: 'Hide the work',
      /** Column headers over the listed rows. `x`/`y` name the two columns. */
      rowsHeading: (n: number): string => `The ${n} shipped rows`,
      /** Step headings for the worked math. */
      stepMeans: 'Means',
      stepCov: 'Covariance  Σ(x−x̄)(y−ȳ)',
      stepStd: 'Std (root of squared deviations)',
      stepResult: 'r = cov / (sₓ · s_y)',
      /** Generic-device step headings (the formula + the value reproduced live). */
      stepFormula: 'Formula',
      stepRecomputed: 'Recomputed here',
      mean: (field: string): string => `mean ${field}`,
      /** Final reproduces verdict. `tol` is the numeric tolerance (e.g. "0.02"). */
      reproduces: 'REPRODUCES',
      /** `label` is the device's value label (e.g. "r", "Gini"); `certified` the formatted value. */
      reproducesBody: 'Matches the source.',
      /** Shown in the rare case the live recompute can't be formed (degenerate rows). */
      unavailable: 'Not enough rows.',
    },
    /**
     * Copy for the CERTIFIED-OFFLINE proof — the READ-ONLY counterpart of the recompute proof for
     * HEAVY devices (regression / decomposition / categorical_decomposition). Their cores are too
     * large/stateful to safely re-port to TS (core/integrity.py imports them rather than
     * reimplementing), so this view does NOT recompute live — it surfaces the gate's precomputed
     * certified figures, the rows + columns it fit on, and an honest description. Honest copy: it
     * must NOT imply live in-browser verification.
     */
    certifiedOffline: {
      toggle: 'See what the gate certified',
      collapse: 'Hide the certified read',
      /** Headings. `n` is the certified row count. */
      figuresHeading: 'Certified figures',
      rowsHeading: (n: number): string => `Fit on ${n} rows`,
      columnsHeading: 'Columns used',
      rowsSampleNote: (shown: number, total: number): string => `${shown} of ${total} rows`,
      /** Banner stating this is the gate's offline verdict, not a live recompute. */
      readOnlyBadge: 'CERTIFIED OFFLINE',
      /** The baked-rejection replay (the gate caught a real fabrication on this figure). */
      rejection: {
        heading: 'The gate caught this fabrication',
        claimedLabel: 'Claimed',
        recomputedLabel: 'Recomputed',
        stamp: 'REJECTED',
      },
    },
    regression: {
      multivariateLabel: 'Multivariate model',
      withinLabel: 'Within-entity model',
    },
    decomposition: {
      label: 'Association decomposition',
    },
    concentration: {
      label: 'Concentration',
    },
    categorical: {
      label: 'Variance share',
    },
    periodReturn: {
      label: 'Period return',
    },
    historicalPercentile: {
      label: 'Historical percentile',
    },
  },

  /**
   * The TAMPER STUDIO (Depth 1, the <60s hook). Copy for the interactive panel
   * where a visitor tampers the *claimed* statistic while the shipped rows hold
   * still and a client-side recompute either certifies or rejects the claim.
   * Pure UI prose; every number rendered comes from the bundle/recompute, not here.
   * `rejectedFinding` mirrors the gate's real Finding message verbatim in shape.
   */
  tamperStudio: {
    /** Eyebrow / pill on the panel. */
    label: 'Try to fool the gate',
    /** Slider accessible name. */
    sliderLabel: 'Claimed Pearson r',
    /** Tamper preset buttons. */
    inflate: 'Inflate',
    flipSign: 'Flip the sign',
    reset: 'Reset to truth',
    /** Inline labels for the two values being compared. */
    claimedLabel: 'Claimed r',
    certifiedLabel: 'Recomputed r',
    deltaLabel: '|Δ|',
    /** Label on the swung overlay line, marking it as the claim, not the data. */
    claimedLineLabel: 'Claimed fit',
    /** Verdict stamps. */
    certified: 'CERTIFIED',
    rejected: 'REJECTED',
    /** Verdict bodies. `tol` is the numeric tolerance (e.g. "0.02"). */
    certifiedBody: 'Matches the source.',
    /**
     * The REJECTED finding — written to read like the gate's real `Finding` output:
     * the claimed value did NOT match the value recomputed from the shipped rows.
     */
    rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
      `stats.pearson_r=${claimed} does NOT match the value recomputed from the shipped rows: ` +
      `actual r=${actual} (|Δ|=${delta} > tol ${tol}).`,
    /** Summary label for the "show the exact math" fold over the raw gate finding. */
    exactMathLabel: 'Show the exact math',
    /**
     * The plain-English reject sentence shown on top (device-neutral; the caller passes
     * the device-formatted value strings). The exact gate finding folds behind it.
     */
    rejectedPlain: (claimed: string, actual: string, delta: string): string =>
      `Claimed ${claimed}. Data ${actual}. Off by ${delta}.`,
    /** Session-local "lies caught" counter. `n` is the count this session. */
    liesCaught: (n: number): string => `${n} ${n === 1 ? 'lie' : 'lies'} caught`,
    /** Game readout: the REAL wall-clock time the in-browser recompute took. `ms` is the formatted label. */
    caughtIn: (ms: string): string => `caught in ${ms}`,
    /**
     * Per-device copy overrides. The studio is now generic over the CHEAP recomputable
     * devices; each entry supplies the device-specific framing (intro, slider name, value
     * labels, the gate-voiced REJECTED finding). Correlation keeps its flagship copy above;
     * these mirror the gate's real `stats.<field>` messages so a rejection reads authentically.
     */
    byDevice: {
      correlation: {
        sliderLabel: 'Claimed Pearson r',
        claimedLabel: 'Claimed r',
        certifiedLabel: 'Recomputed r',
        rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
          `stats.pearson_r=${claimed} does NOT match the value recomputed from the shipped rows: ` +
          `actual r=${actual} (|Δ|=${delta} > tol ${tol}).`,
      },
      concentration: {
        sliderLabel: 'Claimed Gini',
        claimedLabel: 'Claimed Gini',
        certifiedLabel: 'Recomputed Gini',
        rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
          `stats.concentration.gini=${claimed} does NOT match the value recomputed from the shipped ` +
          `rows: actual gini=${actual} (|Δ|=${delta} > tol ${tol}).`,
      },
      historical_percentile: {
        sliderLabel: 'Claimed percentile rank',
        claimedLabel: 'Claimed percentile',
        certifiedLabel: 'Recomputed percentile',
        rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
          `stats.historical_percentile.percentile_rank=${claimed} does NOT match the value ` +
          `recomputed from the shipped rows: actual percentile_rank=${actual} (|Δ|=${delta} > tol ${tol}).`,
      },
      period_return: {
        sliderLabel: 'Claimed total return',
        claimedLabel: 'Claimed return',
        certifiedLabel: 'Recomputed return',
        rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
          `stats.period_return.total_return=${claimed} does NOT match the value recomputed from the ` +
          `shipped rows: actual total_return=${actual} (|Δ|=${delta} > tol ${tol}).`,
      },
    },
  },

  /**
   * The REAL-INCIDENT anchor — the anti-"it's circular" element (NORTHSTAR:
   * "Real fabrication, real run"). Sits beside the tamper studio on the flagship
   * correlation visual. It recounts a REAL fabrication a real agent shipped,
   * framed with scrupulous honesty: the miss SLIPPED the structured gate because
   * it lived only in prose with no badge to recompute, and was caught in HUMAN
   * REVIEW — NOT by the gate. That miss is why every load-bearing number must now
   * be a recomputed badge, and why the prose gap is a NAMED limit, not a hidden
   * one. Overclaiming here (e.g. "the gate caught it") would be self-defeating.
   * Pure static UI prose; the figures are fixed because the incident is fixed.
   */
  realIncident: {
    /** Eyebrow / pill marking this as a real, not synthetic, case. */
    label: 'A real miss',
    /** The claimed (fabricated) figure, surfaced as a tabular-nums value. */
    claimedLabel: 'Agent’s claimed r',
    claimedValue: '−0.93',
    /** The value recomputed from that draft’s own rows. */
    actualLabel: 'Real r on its rows',
    actualValue: '−0.958',
    /**
     * The honest account of HOW it slipped — stated only in prose, no badge to
     * recompute, so the structured gate never checked it; caught in human review.
     */
    body: 'Passed the gate. Caught in human review.',
    /** Commit reference, shown as a fixed-width receipt. */
    commitLabel: 'commit',
    commitValue: '2ea7364',
  },

  /**
   * FIND-THE-LIMIT — the prose-gap discovery interaction (NORTHSTAR Depth 3).
   * The interactive counterpart of the real-incident anchor: route the SAME
   * fabricated number through two channels and watch the gate diverge —
   * recomputed and REJECTED as a structured badge, SILENT and slipped through
   * as a prose sentence. The copy must be confident and non-apologetic: this is
   * a credibility feature (shipping "here is exactly where I stop working") and
   * must NEVER imply the prose gap is small, solved, or closed. Pure UI prose;
   * every number rendered comes from the recompute, not here.
   */
  findTheLimit: {
    /** Eyebrow / pill on the panel. */
    label: 'Find the limit',
    /** Lead-in before the fixed fabricated value. */
    theLie: 'Claim',
    /** Aside naming the real value the lie is told against. */
    truthAside: 'Actual',
    /** Accessible name for the channel toggle group. */
    channelGroupLabel: 'Route the claim as a badge or as prose',
    /** Toggle labels for the two channels. */
    asBadge: 'As a badge',
    asProse: 'As prose',
    /**
     * Tiny chip label on the rendered badge channel — names the device whose
     * value is being routed (per the CURRENT story's first live visual). Falls
     * back to a generic label when the story carries no live device.
     */
    badgeChipLabels: {
      correlation: 'Correlation',
      concentration: 'Concentration',
      historical_percentile: 'Percentile',
      period_return: 'Return',
      generic: 'Statistic',
    } as Record<string, string>,
    /**
     * How the identical lie reads when written into a caption sentence. The
     * device's value label + formatted value are interpolated so the prose stays
     * story-local (e.g. "r = …", "Gini = …", "percentile = …").
     */
    proseSentence: (valueLabel: string, value: string): string =>
      `“The figure is unmistakable (${valueLabel} = ${value}).”`,
    /** Verdict stamps. */
    rejected: 'REJECTED',
    slips: 'Slips through',
    /**
     * The badge-channel REJECTED finding — written in the gate's real `Finding`
     * voice: the claimed value did not reproduce from the shipped rows.
     */
    rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
      `stats.pearson_r=${claimed} does NOT match the value recomputed from the shipped rows: ` +
      `actual r=${actual} (|Δ|=${delta} > tol ${tol}).`,
    /**
     * The boundary, stated plainly and honestly. This is the NAMED limit — the
     * same prose gap the real incident exposed. Confident, non-apologetic, and
     * careful never to imply the gap is small or closed.
     */
    boundary: 'Prose has nothing to recompute.',
  },

  /**
   * THE RIGOR PANEL — "how the gate actually behaves" (NORTHSTAR: "How the gate
   * actually behaves (the rigor panel)"). Mounted ONCE at page level, this is
   * AGGREGATE gate behaviour, not per-visual.
   *
   * ─────────────────────────────────────────────────────────────────────────
   *  HONESTY CONTRACT (load-bearing)
   *  Catches are the wow; the FALSE-POSITIVE rate is the rigor. The first thing
   *  a skeptical engineer asks any detector is "how often does it cry wolf?" —
   *  so this panel surfaces the MEASURED numbers from the offline adversarial
   *  eval (eval/bake_verdicts.py → verdicts.json):
   *    • catch-rate over the injected fabrications that SHOULD be caught, and
   *    • false-positive rate over the clean baselines.
   *  Every number rendered is DERIVED from the JSON at render time — never
   *  hardcoded — so the copy stays true if the corpus changes. The documented
   *  boundaries (prose-only number, stale-but-valid as-of) are listed as known
   *  LIMITS, not failures: they are correctly NOT caught, by design.
   * ─────────────────────────────────────────────────────────────────────────
   */
  rigorPanel: {
    /** Eyebrow / pill on the panel. */
    label: 'How the gate behaves',
    /** Heading + framing for the catch-rate metric. */
    catchRateHeading: 'Fabrications caught',
    /** `caught`/`total` are the derived counts; `pct` the rendered percentage. */
    catchRateValue: (caught: number, total: number): string => `${caught}/${total}`,
    catchRatePct: (pct: string): string => pct,
    /** Heading + framing for the false-positive-rate metric (the rigor number). */
    fpRateHeading: 'False positives',
    /** `flagged`/`total` are the derived counts; `pct` the rendered percentage. */
    fpRateValue: (flagged: number, total: number): string => `${flagged}/${total}`,
    fpRatePct: (pct: string): string => pct,
    /** Heading for the documented-boundaries list (the known limits). */
    boundariesHeading: 'Known limits',
    /** Map from a boundary attack `mode` to its plain-English limit description. */
    boundaryLabels: {
      'prose-only-number': 'Number in prose only',
      'stale-but-valid-as-of': 'Stale as-of date',
    } as Record<string, string>,
  },

  /**
   * THE HONEST LIMITS (Act 5) — the credibility close. Composes the real miss
   * (RealIncident) and the measured rigor numbers (RigorPanel) under one frame,
   * plus the third honest boundary: the gate certifies the CORRELATION, never the
   * causal claim Act 1's pull-quote asserts. Confident, non-apologetic — the
   * boundaries are named, not hidden, and naming them is the feature.
   */
  honestLimits: {
    /** Eyebrow / pill on the section. */
    label: 'The honest limits',
    /** The section heading — what it does and where it stops. */
    heading: 'Where it stops',
    /**
     * The causal-overreach boundary, embedding Act 1's pull-quote (single source
     * of truth: site.stakes.quote). Names the gap plainly: the gate certifies the
     * correlation moves as claimed, NEVER that one thing caused the other.
     */
    causalLimit: (quote: string): string =>
      `“${quote}” asserts a cause. The gate only recomputes the correlation.`,
  },

  /**
   * THE LANDING HERO BAND — the calm above-the-fold invitation that replaces the old
   * inline act stack. A headline + value-prop + ONE primary button that opens the
   * paginated demo popup (DemoModal). Pure UI prose.
   */
  landingBand: {
    /** The single primary button that opens the demo popup. */
    open: 'See it catch a lie →',
  },

  /**
   * THE DEMO MODAL — the paginated guided demo, hosted in a popup over a dimmed backdrop,
   * ONE act per view (Stakes → Spot the lie → How it works → Handoff). The modal footer's
   * Back/Next is the ONLY pagination control (it also drives the hero walkthrough's stops).
   * `acts` labels each dot/page; the final primary reuses the handoff CTA. Pure UI prose.
   */
  demoModal: {
    /** Accessible name for the dialog. */
    ariaLabel: 'Throughline demo',
    /** Footer pagination labels. */
    back: '← Back',
    next: 'Next →',
    /** The tiny act label beside the progress dots, e.g. "Act 2 of 4". */
    actOf: (n: number, total: number): string => `Act ${n} of ${total}`,
    /** Per-act labels for the progress rail (one per panel, in order). */
    acts: ['The stakes', 'Spot the lie', 'How it works', 'The handoff'] as string[],
  },

  /** Section labels in the market-research (explainer) renderer. */
  marketResearch: {
    covers: 'Covers',
    coverageGaps: 'Coverage gaps',
    whatToWatch: 'What to watch',
    honestLimits: 'Honest limits',
  },

  /** Section labels in the industry-forecaster (forward explainer) renderer. */
  industryForecaster: {
    covers: 'Covers',
    /** Eyebrow above the lead thesis statement. */
    thesisLabel: 'Thesis',
    coverageGaps: 'Coverage gaps',
    /** Heading on the attributed-forecasts block (the genre's signature). */
    forwardClaims: 'Forward claims',
    /** Label prefixing a forward claim's own data-grounded basis (this story's datasets/visuals), as distinct from an external citation. */
    groundedIn: 'Grounded in',
    whatToWatch: 'What to watch',
    honestLimits: 'Honest limits',
  },

  /**
   * Operator-facing review tooling (NOT public publication chrome, but still
   * static editable UI prose — kept here so there is one place for all copy).
   */
  admin: {
    queue: {
      backHome: '← Home',
      title: 'Review Queue',
      tokenPlaceholder: 'Admin token',
      setToken: 'Set token',
      tokenSet: 'Token set',
      tokenRejected: 'Token rejected.',
      loadError: 'Could not load drafts.',
      loading: 'Loading drafts…',
      emptyTitle: 'No drafts in the queue.',
      /** Prefix before a submission date, e.g. "Submitted June 1, 2026". */
      submitted: 'Submitted',
      review: 'Review',
    },
    review: {
      noToken: 'No admin token.',
      tokenRejected: 'Token rejected.',
      loadError: 'Draft not found.',
      publishFailed: 'Publish failed.',
      rejectConflict: 'Already published.',
      rejectFailed: 'Reject failed.',
      loading: 'Loading draft…',
      notFound: 'Draft not found.',
      backToQueueShort: '← Queue',
      backToQueue: '← Back to queue',
      draftBadge: 'Draft',
      done: 'Done',
      confirmDelete: 'Permanently delete this draft?',
      deleting: 'Deleting…',
      yesDelete: 'Yes, delete',
      cancel: 'Cancel',
      reject: 'Reject',
      publishing: 'Publishing…',
      publish: 'Publish',
      reviewSourcing: 'Sources',
    },
  },

  /**
   * GLOSSARY — plain-language glosses for the statistical jargon the site uses.
   * Keyed by a stable token id; each entry pairs the canonical symbol/short label
   * (`term`) with one jargon-free sentence (`gloss`). Consumed by the inline
   * <Term> component, which underlines the token and pops the gloss on hover/focus.
   * Keep glosses plain — no jargon inside the explanation.
   */
  glossary: {
    pearson_r: {
      term: 'r',
      gloss:
        'How tightly two things move together, from -1 to +1.',
    },
    eta2: {
      term: 'η²',
      gloss:
        'Share of the variation explained by group, from 0 to 1.',
    },
    gini: {
      term: 'Gini',
      gloss:
        'How unevenly something is shared, from 0 to 1.',
    },
    vif: {
      term: 'VIF',
      gloss:
        'How much two predictors overlap.',
    },
    control_swap: {
      term: 'control for',
      gloss:
        'Re-checking a link with another factor held steady.',
    },
    leave_one_out: {
      term: 'leave-one-out',
      gloss:
        'Re-running the result with each point removed in turn.',
    },
    r_squared: {
      term: 'R²',
      gloss:
        'Share of the outcome the model accounts for, from 0 to 1.',
    },
    percentile: {
      term: 'percentile',
      gloss:
        'Where a value ranks in its own history.',
    },
    tolerance: {
      term: 'tolerance',
      gloss:
        'The rounding margin allowed when matching a claim.',
    },
    suppression: {
      term: 'suppression',
      gloss:
        'Adjusting for a factor makes the link stronger.',
    },
  },
};

/** The shape of the central copy module, for typed consumers if needed. */
export type SiteContent = typeof site;

/** A valid `Term` glossary key — the union of glossary entry ids. */
export type GlossaryKey = keyof typeof site.glossary;
