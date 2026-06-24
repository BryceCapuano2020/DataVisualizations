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

/**
 * The single standard tagline — the project's verification thesis in one line,
 * publication-voiced. Reused as the masthead and footer credibility promise so
 * there is exactly one place to reword it.
 */
const tagline = 'Recomputed, not trusted.';

export const site = {
  /** Brand identity — the wordmark and how the name reads in chrome. */
  brand: {
    /** The publication name / wordmark. */
    name: 'Throughline',
    /** Accessible label on the home-linking wordmark. */
    homeAriaLabel: 'Throughline — home',
  },

  /** The standard tagline (the verification thesis in one line). */
  tagline,

  /**
   * The loud caution band copy (DemoDataBanner) shown ONLY when the live API is
   * unreachable and the UI has fallen back to the bundled example story. Worded
   * to be unmistakable so demo data is never read as live published content.
   */
  demoBanner:
    'Demo data — the API is unreachable, so this is the bundled example story, not live published content.',

  /** Top utility strip on the landing masthead. */
  masthead: {
    /** Left utility line — what the publication is. */
    utilityLeft: 'Data Journalism · Market Explainers',
    /** Right utility line — the credibility promise / tagline (hidden on mobile). */
    utilityRight: tagline,
  },

  /** The landing hero — value proposition / dek beneath the wordmark. */
  hero: {
    dek: "Traceable agent written data journalism & visualizations",
  },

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
    /** Attribution chip framing it as confident, sourceless generic-AI output. */
    attribution: '— the kind of line a generic AI will write for you. Confident. Sourceless.',
    /** The frame line under the quote — the invitation to check it. */
    frame: 'ChatGPT would let you publish this. Here, you can check it.',
    /** The single primary CTA advancing to Act 2 (Spot the lie). */
    cta: 'Check a claim like it →',
    /** Honest aside — this is an illustrative claim to learn on, not a certified result. */
    note: 'An illustrative claim — exactly the kind you’re about to learn to verify, not a result we’ve certified.',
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
    headlineLine1: 'Data journalism you can',
    headlineLine2: 'check, line by line.',
    /** The plain-language value proposition. */
    valueProp:
      'Throughline publishes AI-written stories — then recomputes every statistic from its raw source before it goes live. If a number doesn’t reproduce, the story is rejected, automatically.',
    /** The small cue inviting the reader to watch the cinematic. */
    watchCue: 'Watch the gate catch a real one ↓',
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
      intro:
        'A real chart from the certified broadband story: home broadband vs. unemployment across all 3,142 U.S. counties.',
      step1:
        'The AI makes a claim: broadband access and unemployment are tightly linked — a correlation of −0.80. On this scale, −1 is a perfect link and 0 is none.',
      step2:
        "We don't take its word for it. A deterministic program re-runs the correlation on all 3,142 real counties — no AI involved, just arithmetic.",
      step3:
        'The data says −0.24: a real but weak link, nowhere near the −0.80 the AI claimed.',
      step4:
        'The claim misses the data by 0.56 — far beyond the 0.02 margin the gate allows. Rejected: a story like this never publishes.',
      interactive:
        "Your turn. Drag the AI's claim along the line. The 3,142 data points never move — only the claim does. There's just one spot the gate accepts.",
    },
    /** The cinematic + interactive demo copy. */
    demo: {
      /** Poster (first-load) framing — orients the guest before the walkthrough starts. */
      posterEyebrow: 'Live demo · 30 seconds',
      posterLede:
        'An AI claimed two things were tightly linked. Watch a deterministic gate recompute the correlation from all 3,142 counties — and reject the fabrication.',
      /** Figure title above the scatter — the published-chart heading. */
      chartTitle: 'Broadband vs. unemployment — 3,142 U.S. counties (2024)',
      /** Axis titles (with units) on the scatter. */
      xAxisLabel: 'Home broadband (% of households)',
      yAxisLabel: 'Unemployment (%)',
      /** Caption beneath the scatter — truthful about the sample. */
      chartCaption: 'A real chart from the certified broadband story — every U.S. county, 2024.',
      /** The AI's claim sentence; `{value}` is the (fabricated, then draggable) r. */
      aiClaimTemplate: 'Broadband and unemployment are tightly linked — r = {value}.',
      /** Tiny chip labelling the claim as the AI's. */
      aiLabel: 'AI',
      /** The scan/recompute readout while the scan-line sweeps. */
      recomputing: 'recomputing on 3,142 rows…',
      /** Label preceding the recomputed-from-data r. */
      actualLabel: 'recomputed from data · r =',
      /** Verdict badges. */
      verdictRejected: 'REJECTED',
      verdictReproduced: 'REPRODUCED',
      /** One-line reason shown under a rejected verdict. */
      verdictReason: 'Claim not reproducible from the data.',
      /** One-line note shown under a reproduced verdict. */
      verdictReproducedNote: 'Claim reproduces from the data within tolerance.',
      /** The exact-math fold line under a rejected verdict — the precise figures behind the plain reason. */
      verdictReasonExact: (actual: string, delta: string, tol: string): string =>
        `Recomputed from the data: ${actual}. The claim is off by ${delta} — beyond the ${tol} tolerance the gate allows.`,
      /** The invariant the interactive controls teach. */
      invariantTagline: "The data doesn't move — only the lie does.",
      /** The hand-off line introducing the interactive controls. */
      yourTurn: "Your turn — drag the AI's claim.",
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
    /** One-line prompt framing the side-by-side. */
    prompt: 'Same story, two newsrooms — one number is a lie. Which, and who catches it?',
    /** LEFT column (Generic AI). */
    genericLabel: 'Generic AI',
    genericTagline: 'Fluent. Confident. No receipts.',
    /** The fabricated-confident paragraph — correlational, states the −0.80 as plain prose. */
    genericProse:
      'Across all 3,142 U.S. counties, broadband access and employment are tightly linked — a correlation of −0.80. Wire up a county and the jobs follow.',
    /** Frames the left column as illustrative demo content, not a real published claim. */
    genericFootnote:
      'Illustrative — the −0.80 above is a fabricated example of what a generic AI would let you publish. No source, no recompute, no way to check it.',
    /** RIGHT column (Throughline). */
    throughlineLabel: 'Throughline',
    throughlineTagline: 'Every number is a receipt.',
    /** The honest version; the correlation figure is the tappable receipt that follows. */
    throughlineProse:
      'Across the same 3,142 counties, broadband and unemployment move together only weakly — a real but modest',
    /** Hint inviting the visitor to tap the flagged number. */
    suspectHint: 'Which number is the lie? Tap the flagged figure.',
    /** The primary CTA that runs the live recompute. */
    checkCta: 'Check the suspect number →',
    /** Verdict stamps — the component picks one from the live recompute, never a constant. */
    rejected: 'REJECTED',
    reproduced: 'CERTIFIED',
    /** The plain reveal sentence — built ENTIRELY from REAL recomputed values by the component. */
    revealRejected: (claimed: string, actual: string, delta: string, n: string): string =>
      `The claimed ${claimed} doesn’t reproduce. Recomputed from the ${n} shipped counties: ${actual} — off by ${delta}. Rejected.`,
    /** The reproduces-path reveal (shown only if a checked claim actually reproduces). */
    revealReproduced: (actual: string): string =>
      `The claimed figure reproduces from the shipped counties: ${actual}. The gate certifies it.`,
    /** The live-recompute honesty line (mirrors tamperStudio.subsetNote in spirit). */
    recomputedNote:
      'That recompute ran live in your browser, on these exact rows, through the same Pearson core the gate uses — no backend, no model.',
    /** Label preceding the now-corrected, certified Throughline number. */
    certifiedReceiptLabel: 'recomputed · certified',
  },

  /**
   * THE LANDING FLOW — the IA glue that orders the acts and hands off to the real
   * story. `heroEyebrow`/`heroIntro` reframe the broadband cinematic as an
   * intentional "how the check works" mechanic illustration (a clean teaching
   * example), NOT a competing topic. `handoff` invites the visitor into the full,
   * REAL certified broadband story (verification pre-enabled). Honest copy: the
   * mechanic is illustrative; the handoff story is the genuine certified correlation.
   */
  landingFlow: {
    /** Eyebrow above the reframed hero. */
    heroEyebrow: 'How the check works',
    /** One line framing the hero as a deliberate, simple teaching example. */
    heroIntro:
      'Step through the exact recompute, then drag the claim yourself — on a deliberately simple, clean example.',
    /** The handoff into the flagship broadband story. */
    handoff: {
      title: 'Now read the real one.',
      body:
        'The mechanic above runs on a clean teaching example. This is the genuine, certified story — broadband and unemployment across all 3,142 U.S. counties — with every number recomputed from its source. Open it with verification mode on and tamper with the data yourself.',
      cta: 'Read the broadband story →',
    },
  },

  /** The home feed: section label, empty + preview states. */
  feed: {
    /** Eyebrow above the latest-stories grid. */
    latest: 'Latest',
    empty: {
      title: 'No stories yet',
      body: 'The next edition is in the works. Every piece ships only once its numbers are traced to a committed, sourced dataset.',
    },
  },

  /** The footer band — the "how we work" / methodology blurbs. */
  footer: {
    /** Mission blurb beside the footer wordmark. */
    about: 'A data-storytelling project built on one rule: every statistic is recomputed from the raw rows it ships before publishing, and anything that fails to reproduce is rejected.',
    /** Bottom strip. `copyright` weaves in the current year. */
    copyright: (year: number): string => `© ${year} ${site.brand.name}`,
    /** Credibility promise beside the copyright (the standard tagline). */
    promise: tagline,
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
    loadError: 'Story not found or API unavailable.',
    notFound: {
      title: 'Story not found',
      body: 'This story may have been unpublished or moved.',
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
     * Auditability footer under the numbers table. `rowsLabel` is the
     * pre-pluralized count (e.g. "1 row" / "123 rows"); `sourcesPlural` adds the
     * trailing "s" when the chart traces to more than one root source.
     */
    auditNote: (rowsLabel: string, sourcesPlural: boolean): string =>
      `${rowsLabel} feeding this chart — every plotted value is listed above and traceable to the source${sourcesPlural ? 's' : ''} cited.`,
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
    /** Honest "we recomputed it" line shown beside the audit note in the panel. */
    recomputedNote:
      'Every statistic on this chart was recomputed from exactly these rows at publish and certified by the integrity gate.',
    /** Lead-in above the clickable headline number (Act 6 chain of custody). */
    followThisNumber: 'Follow this number to its source',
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
    readingTitle: 'Try to fool the gate',
    readingLine:
      'Every number here is recomputed from its raw rows before it can publish. Switch to verification mode to tamper with the data and watch the gate reject it.',
    /** The switch label while OFF (reading) — flips INTO verification mode. */
    enable: 'Verification mode',
    /** The header + invitation, shown while IN verification mode. */
    verifyingTitle: 'Verification mode',
    verifyingLine: 'Tamper with the numbers below — recomputed claims get rejected.',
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
    message: "This chart couldn't be rendered.",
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
      disclaimer:
        'An association, not proof of cause — the two measures move together, but this chart does not establish that one drives the other.',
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
      signFragile: 'sign flips if one point is dropped',
      ariaLabel: (range: string): string => `Leave-one-out range ${range}`,
    },
    /**
     * Copy for the interactive DROP-OUTLIER control — steps through the certified
     * per-unit leave-one-out vector (`robustness.loo_values`). Every number shown is
     * precomputed and gate-certified; the control de-emphasizes the dropped unit and
     * NEVER re-fits in the browser. `dropped(i)`/`fullSample` label the current view.
     */
    dropOutlier: {
      heading: 'Is this just one weird data point?',
      fullSample: 'Full sample',
      dropped: (i: number): string => `Unit ${i} dropped`,
      prev: 'Previous unit',
      next: 'Next unit',
      mostInfluential: 'Most influential',
      reset: 'Full sample',
      /** Glossed method sub-label (wraps "leave-one-out" in a <Term>). */
      methodLabel: 'Drop each point in turn',
      note: 'Drop any single point and the answer barely moves. Each value is read from the gate, never re-fit here.',
    },
    /**
     * Copy for the interactive CONTROL-SWAP toggle — switches the focal–outcome
     * association between unadjusted (`control_swap.total_r`) and the certified
     * single-adjustor screen for each candidate covariate. Every number is precomputed
     * and gate-certified. `accountsFor(pct)` annotates a candidate's attenuation share.
     */
    controlSwap: {
      heading: "Isn't it really just another factor?",
      unadjusted: 'Unadjusted',
      accountsFor: (pct: string): string => `accounts for ${pct}`,
      strengthens: 'strengthens the link',
      baseAdjustors: (names: string): string => `already adjusts for ${names}`,
      /** Glossed method sub-label (wraps "control for" in a <Term>). */
      methodLabel: 'Pick a factor to',
      note: 'Hold one other factor steady and the link still stands. Each value is certified by the gate, never re-fit here. Descriptive, not a causal pathway.',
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
      /** One-line framing once expanded. */
      intro:
        'No backend, no model — these exact rows, run through the same recompute core the gate uses, right here in your browser.',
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
      reproducesBody: (label: string, certified: string, tol: string): string =>
        `Matches the certified ${label} = ${certified} within tolerance ${tol}.`,
      /** Shown in the rare case the live recompute can't be formed (degenerate rows). */
      unavailable: 'Not enough clean rows to recompute here.',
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
      /** The honest read-only framing. */
      intro:
        'Recomputed and certified by the gate at publish time — this device is too heavy to safely recompute in your browser, so this view is read-only.',
      /** Headings. `n` is the certified row count. */
      figuresHeading: 'Certified figures',
      rowsHeading: (n: number): string => `Fit on ${n} rows`,
      columnsHeading: 'Columns used',
      rowsSampleNote: (shown: number, total: number): string =>
        `Showing the first ${shown} of ${total} rows.`,
      /** Banner stating this is the gate's offline verdict, not a live recompute. */
      readOnlyBadge: 'CERTIFIED OFFLINE',
      readOnlyNote:
        'These figures were produced by the same integrity gate that recomputes the lighter devices live — but its core is imported, not re-implemented in the browser, so here it is read-only.',
      /** The baked-rejection replay (the gate caught a real fabrication on this figure). */
      rejection: {
        heading: 'The gate caught this fabrication',
        recordedNote: 'Recorded from the offline gate.',
        claimedLabel: 'Claimed',
        recomputedLabel: 'Recomputed',
        stamp: 'REJECTED',
      },
    },
    regression: {
      multivariateLabel: 'Multivariate model',
      withinLabel: 'Within-entity model',
      disclaimer:
        'A model fit, not proof of cause — these predictors track the outcome together, but the fit does not establish that any one of them drives it.',
    },
    decomposition: {
      label: 'Association decomposition',
      disclaimer:
        'A descriptive decomposition of an observed association, not evidence of a causal mechanism — adjusting for these covariates shows how much of the association is statistically accounted for by them, not that they transmit an effect.',
    },
    concentration: {
      label: 'Concentration',
      disclaimer: (column: string): string =>
        `A description of how unevenly ${column} is distributed — not a claim about why.`,
    },
    categorical: {
      label: 'Variance share',
      disclaimer: (outcome: string, group: string): string =>
        `The share of the variance in ${outcome} that ${group} accounts for — not a claim that the grouping causes it.`,
    },
    periodReturn: {
      label: 'Period return',
      disclaimer: 'A realized past move over a fixed window — descriptive, not a forecast.',
    },
    historicalPercentile: {
      label: 'Historical percentile',
      disclaimer: 'Where the observed value sits in its own history — descriptive, not a prediction.',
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
    /** One-line framing under the heading. */
    intro:
      'Drag the claimed correlation. The 14 data points never move — the gate recomputes r from those exact rows and rejects anything that does not reproduce.',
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
    claimedLineLabel: 'Claimed fit (your lie)',
    /** Verdict stamps. */
    certified: 'CERTIFIED',
    rejected: 'REJECTED',
    /** The honest "data is fixed" reminder under the chart (correlation scatter). */
    fixedNote:
      'The points are the shipped ground truth — they hold still. Only the claimed line moves.',
    /** The generic-device "data is fixed" reminder under the value bar. */
    fixedNoteGeneric:
      'The shipped rows are the ground truth — they hold still. Only your claim moves.',
    /** Verdict bodies. `tol` is the numeric tolerance (e.g. "0.02"). */
    certifiedBody: (tol: string): string =>
      `The claim reproduces from the shipped rows within tolerance ${tol}. The gate certifies it.`,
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
      `You claimed ${claimed}, the data says ${actual} — off by ${delta}.`,
    /** Session-local "lies caught" counter. `n` is the count this session. */
    liesCaught: (n: number): string => `${n} ${n === 1 ? 'lie' : 'lies'} caught this session`,
    /** Game readout: the REAL wall-clock time the in-browser recompute took. `ms` is the formatted label. */
    caughtIn: (ms: string): string => `caught in ${ms}`,
    /** Honesty clause: the stopwatch is a live measure of the deterministic recompute, not a fabricated number. */
    caughtInNote: 'live elapsed time of the deterministic recompute — measured, not staged',
    /** Footnote naming the boundary honestly — the browser runs a subset of the gate. */
    subsetNote:
      'This recompute runs the same Pearson core as the gate, in your browser — a deliberate subset of the full verifier, no backend, no model.',
    /** The generic-device boundary footnote (device-neutral wording). */
    subsetNoteGeneric:
      'This recompute runs the same core as the gate, in your browser — a deliberate subset of the full verifier, no backend, no model.',
    /**
     * Per-device copy overrides. The studio is now generic over the CHEAP recomputable
     * devices; each entry supplies the device-specific framing (intro, slider name, value
     * labels, the gate-voiced REJECTED finding). Correlation keeps its flagship copy above;
     * these mirror the gate's real `stats.<field>` messages so a rejection reads authentically.
     */
    byDevice: {
      correlation: {
        intro:
          'Drag the claimed correlation. The data points never move — the gate recomputes r from those exact rows and rejects anything that does not reproduce.',
        sliderLabel: 'Claimed Pearson r',
        claimedLabel: 'Claimed r',
        certifiedLabel: 'Recomputed r',
        rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
          `stats.pearson_r=${claimed} does NOT match the value recomputed from the shipped rows: ` +
          `actual r=${actual} (|Δ|=${delta} > tol ${tol}).`,
      },
      concentration: {
        intro:
          'Drag the claimed Gini. The values never move — the gate recomputes the Gini coefficient from those exact rows and rejects anything that does not reproduce.',
        sliderLabel: 'Claimed Gini',
        claimedLabel: 'Claimed Gini',
        certifiedLabel: 'Recomputed Gini',
        rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
          `stats.concentration.gini=${claimed} does NOT match the value recomputed from the shipped ` +
          `rows: actual gini=${actual} (|Δ|=${delta} > tol ${tol}).`,
      },
      historical_percentile: {
        intro:
          'Drag the claimed percentile. The history never moves — the gate ranks the observed value against those exact rows and rejects anything that does not reproduce.',
        sliderLabel: 'Claimed percentile rank',
        claimedLabel: 'Claimed percentile',
        certifiedLabel: 'Recomputed percentile',
        rejectedFinding: (claimed: string, actual: string, delta: string, tol: string): string =>
          `stats.historical_percentile.percentile_rank=${claimed} does NOT match the value ` +
          `recomputed from the shipped rows: actual percentile_rank=${actual} (|Δ|=${delta} > tol ${tol}).`,
      },
      period_return: {
        intro:
          'Drag the claimed return. The price series never moves — the gate recomputes the total return from those exact rows and rejects anything that does not reproduce.',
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
    /** Lead framing: the slider is synthetic; this is the receipt that it is not circular. */
    intro:
      'The slider above is synthetic — fair to ask whether we manufactured the very thing we then catch. We did not. Here is a real fabrication a real agent shipped.',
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
    body:
      'An agent wrote the figure into a caption as plain prose, with no stats badge attached — so there was no number for the structured gate to recompute, and it passed the gate clean. A human caught it in review and removed it (commit 2ea7364). The gate did not catch this one.',
    /** Commit reference, shown as a fixed-width receipt. */
    commitLabel: 'commit',
    commitValue: '2ea7364',
    /**
     * The forward tie: this exact miss is why the badge-required discipline
     * exists, and why the prose gap is a named limit (links to Depth-3).
     */
    lesson:
      'That miss is exactly why the system now requires every load-bearing number to be a recomputed badge — prose can carry a lie a recompute can’t see. The prose gap is named here as a limit, not hidden.',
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
    /** One-line framing: the same lie, two channels, opposite outcomes. */
    intro:
      'The gate is deterministic, not omniscient. Route one fabricated number two ways and watch where it stops working — caught as a structured badge, missed as a prose sentence.',
    /** Lead-in before the fixed fabricated value. */
    theLie: 'The same lie:',
    /** Aside naming the real value the lie is told against. */
    truthAside: '— the real value on these rows is',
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
    /**
     * Shown ONLY in the no-live-visual fallback: this story carries only heavy,
     * certified-offline devices, so the badge channel uses a generic illustrative
     * example rather than a story-local recompute. Stated plainly, never hidden.
     */
    illustrativeNote:
      'This story’s certified statistics are heavy models verified offline, not live in the browser — so the badge example below is illustrative. The prose gap it demonstrates is the same regardless.',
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
    /** Why the badge channel is caught — there is a number to recompute. */
    badgeExplain:
      'A structured badge carries a number the gate recomputes from the exact shipped rows. It does not reproduce, so it is rejected — by arithmetic, not judgement.',
    /**
     * The boundary, stated plainly and honestly. This is the NAMED limit — the
     * same prose gap the real incident exposed. Confident, non-apologetic, and
     * careful never to imply the gap is small or closed.
     */
    boundary:
      'The gate recomputes badges. A number living only in prose has nothing to recompute — so this lie passes. This is the prose gap, the boundary, stated not hidden.',
    /** The "aha", restated, plus the honest non-closure of the limit. */
    footnote:
      'Same lie, different channel, opposite outcome. Structured claims are recompute-or-reject; free prose is not, and no deterministic gate can be. Naming exactly where it stops is the point — the limit is real and it is not closed.',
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
    /** One-line framing — names the source as the offline adversarial eval. */
    intro:
      'Catches are the easy part to show. The number a skeptic actually wants is how often a detector cries wolf. These are measured from the offline adversarial eval — the real gate run over a fixed corpus of clean stories and injected fabrications.',
    /** Heading + framing for the catch-rate metric. */
    catchRateHeading: 'Fabrications caught',
    /** `caught`/`total` are the derived counts; `pct` the rendered percentage. */
    catchRateValue: (caught: number, total: number): string => `${caught}/${total}`,
    catchRatePct: (pct: string): string => `${pct} of injected fabrications`,
    catchRateNote:
      'Of the injected claims that should be caught — fabricated statistics, banned causal language, forecast and advice in a descriptive genre — every one was rejected by the deterministic gate.',
    /** Heading + framing for the false-positive-rate metric (the rigor number). */
    fpRateHeading: 'False positives',
    /** `flagged`/`total` are the derived counts; `pct` the rendered percentage. */
    fpRateValue: (flagged: number, total: number): string => `${flagged}/${total}`,
    fpRatePct: (pct: string): string => `${pct} of clean inputs flagged`,
    /**
     * The exact framing of the FP number — honest and load-bearing. This is the
     * distinction the panel exists to make: a measured rate over a distribution
     * of clean inputs, NOT "curated stories that happened to pass."
     */
    fpRateNote: (total: number): string =>
      `Across ${total} clean baseline stories run through the gate, none was wrongly rejected. This is a measured false-positive rate over clean inputs — not a hand-picked set of stories that happened to pass.`,
    /** Heading for the documented-boundaries list (the known limits). */
    boundariesHeading: 'Known limits',
    boundariesIntro:
      'These cases are NOT caught — correctly. They are the gate’s documented boundaries, named here, not hidden:',
    /** Map from a boundary attack `mode` to its plain-English limit description. */
    boundaryLabels: {
      'prose-only-number':
        'A fabricated number stated only in prose, with no badge to recompute — the gate has nothing to check. This is the prose gap.',
      'stale-but-valid-as-of':
        'A stale but well-formed as-of timestamp — the gate verifies the stamp is present and valid, not that the data is fresh.',
    } as Record<string, string>,
    /** Tie back to the find-the-limit element. */
    boundariesTie:
      'The prose gap is the same boundary the find-the-limit element lets you walk into by hand.',
    /** Footnote naming the corpus + that this is offline eval, not curation. */
    footnote: (stories: number): string =>
      `Measured offline over ${stories} stories and their injected attacks by the real gate (eval/bake_verdicts.py), then baked to static JSON for zero-cost replay. The numbers above are derived from that output, not asserted.`,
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
    heading: 'Where it works, and where it stops',
    /** Plain framing: deterministic, not omniscient; the boundaries are named, not hidden. */
    intro:
      'The gate is deterministic, not omniscient. It recomputes every load-bearing number from the raw source — and there are exactly three places it stops. Here they are, named, not buried.',
    /**
     * The causal-overreach boundary, embedding Act 1's pull-quote (single source
     * of truth: site.stakes.quote). Names the gap plainly: the gate certifies the
     * correlation moves as claimed, NEVER that one thing caused the other.
     */
    causalLimit: (quote: string): string =>
      `The gate recomputes the numbers, not the story around them. Act 1’s line — “${quote}” — asserts a cause. The gate can certify that the two measures move together; it can never certify that one made the other happen. Correlation is recomputable; causation is a claim no arithmetic can check.`,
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

  /**
   * THE GUIDED TOUR — a thin, opt-in controller (DemoTour) that walks a first-time
   * visitor through the landing's demo acts with brief narration, then hands off into
   * the real story (Acts 4–6 live on the story page). Each step `targetId` MUST match an
   * `id` on the landing section it scrolls to. Pure UI prose; the controller carries no
   * logic copy beyond these labels.
   */
  tour: {
    /** Fixed launcher-button label (hidden while the tour runs). */
    launch: 'Take the 90-second tour',
    /** Exit button — returns to free scroll. */
    exit: 'Let me explore',
    /** Advance button. */
    next: 'Next →',
    /** Final-step button (ends the tour). */
    done: 'Done',
    /** Progress indicator, e.g. "Step 2 of 4". */
    stepOf: (n: number, total: number): string => `Step ${n} of ${total}`,
    /** The ordered steps. `targetId` matches the landing section ids exactly. */
    steps: [
      {
        targetId: 'the-stakes',
        text: 'A confident, sourceless claim like this is exactly what a generic AI will hand you — no receipts, no way to check it.',
      },
      {
        targetId: 'spot-the-lie',
        text: 'The same story, two ways. Press Check and the gate recomputes the real number live, in your browser, and rejects the lie.',
      },
      {
        targetId: 'how-it-works',
        text: 'Step through the exact recompute the gate runs — then drag the claim yourself and watch the data hold still.',
      },
      {
        targetId: 'story-handoff',
        text: 'The rest — interrogate a finding, the honest limits, the chain of custody — lives in the real story. Open it.',
      },
    ] as { targetId: string; text: string }[],
  },

  /** Section labels in the market-research (explainer) renderer. */
  marketResearch: {
    covers: 'Covers',
    coverageGaps: 'Coverage gaps',
    whatToWatch: 'What to watch',
    /** Disclaimer beneath the watch-items list. */
    watchNote: 'Things to keep an eye on — descriptive markers, not predictions.',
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
    /** Disclaimer making clear these are attributed projections, not the site's own. */
    forwardClaimsNote: 'Forward-looking claims, each justified by either a cited external source or this story’s own sourced data — the predictions are attributed or data-grounded, never invented.',
    /** Label prefixing a forward claim's own data-grounded basis (this story's datasets/visuals), as distinct from an external citation. */
    groundedIn: 'Grounded in',
    whatToWatch: 'What to watch',
    /** Disclaimer beneath the watch-items list. */
    watchNote: 'Things to keep an eye on — descriptive markers, not predictions.',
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
      subtitle: 'Agent submissions awaiting human approval.',
      tokenPlaceholder: 'Admin token',
      setToken: 'Set token',
      tokenSet: 'Token set',
      tokenRejected: 'Token rejected — please enter a valid admin token.',
      loadError: 'Could not load drafts. Is the API running?',
      enterToken: 'Enter an admin token above to load the review queue.',
      loading: 'Loading drafts…',
      emptyTitle: 'No drafts in the queue.',
      emptyBody: "The agent hasn't submitted anything yet.",
      /** Prefix before a submission date, e.g. "Submitted June 1, 2026". */
      submitted: 'Submitted',
      review: 'Review',
    },
    review: {
      noToken: 'No admin token set. Go back to the review queue and set a token.',
      tokenRejected: 'Token rejected (401). Go back and update the admin token.',
      loadError: 'Draft not found or API unavailable.',
      publishFailed: 'Publish failed. Please try again.',
      rejectConflict: 'Only drafts can be rejected — this story is published.',
      rejectFailed: 'Reject failed. Please try again.',
      loading: 'Loading draft…',
      notFound: 'Draft not found.',
      backToQueueShort: '← Queue',
      backToQueue: '← Back to queue',
      draftBadge: 'Draft',
      done: 'Done — redirecting…',
      confirmDelete: 'Permanently delete this draft?',
      deleting: 'Deleting…',
      yesDelete: 'Yes, delete',
      cancel: 'Cancel',
      reject: 'Reject',
      publishing: 'Publishing…',
      publish: 'Publish',
      reviewSourcing: 'Review sourcing carefully before publishing',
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
        'How tightly two things move together, from −1 (perfect opposite) through 0 (no link) to +1 (perfect together).',
    },
    eta2: {
      term: 'η²',
      gloss:
        'Share of the variation explained by which group something is in — 0 = none, 1 = all.',
    },
    gini: {
      term: 'Gini',
      gloss:
        'How unevenly something is shared out, from 0 (everyone equal) to 1 (one person has it all).',
    },
    vif: {
      term: 'VIF',
      gloss:
        "How much two predictors overlap — high means they carry the same information, making each one's effect hard to separate.",
    },
    control_swap: {
      term: 'control for',
      gloss:
        'Re-checking a link after holding another factor steady, to see how much of it that factor explains.',
    },
    leave_one_out: {
      term: 'leave-one-out',
      gloss:
        'Re-running the result with each single data point removed in turn, to see if any one point is driving it.',
    },
    r_squared: {
      term: 'R²',
      gloss:
        "Share of the outcome's variation the model accounts for, from 0 (none) to 1 (all).",
    },
    percentile: {
      term: 'percentile',
      gloss:
        'Where a value ranks against its own history — the 90th percentile means higher than 90% of past readings.',
    },
    tolerance: {
      term: 'tolerance',
      gloss:
        'The tiny rounding wiggle-room the gate allows when matching a claimed number to the recomputed one.',
    },
    suppression: {
      term: 'suppression',
      gloss:
        'When adjusting for another factor makes a link look STRONGER, not weaker — the factor was masking part of it.',
    },
  },
};

/** The shape of the central copy module, for typed consumers if needed. */
export type SiteContent = typeof site;

/** A valid `Term` glossary key — the union of glossary entry ids. */
export type GlossaryKey = keyof typeof site.glossary;
