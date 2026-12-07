/**
 * Dependency-free TypeScript runtime for narrated data-video layout measurement,
 * scene-owned narration key binding, cross-language kind parity, and eased
 * frame-locked scroll interpolation.
 *
 * Uses strictly erasable TypeScript syntax so Node 24+ can execute this module
 * directly with zero build step while `tsc --strict` verifies full type safety.
 */

/**
 * Single column-width authority in pixels.
 *
 * Both mounts (the off-screen measure mount and the visible display column)
 * must read this constant directly with zero arithmetic. Measuring in a wider
 * container than the display column produces shorter wrapped text blocks,
 * causing every measured `offsetTop` to systematically underestimate its true
 * displayed offset and compounding scroll drift down the document.
 */
export const SCENE_COLUMN_WIDTH = 1052;

/** Visible height of the scrolling report viewport in pixels. */
export const SCENE_VIEWPORT_HEIGHT = 860;

/** Trailing slack below the final scene so the last block can scroll into view. */
export const SCENE_SCROLL_PADDING = 500;

/** Content kept visible above a scene's top edge when scrolled into focus. */
export const SCENE_REVEAL_PADDING = 60;

/**
 * Canonical built-in scene kinds shared across the Python contract compiler
 * and the TypeScript rendering runtime.
 *
 * Kept as a runtime `as const` tuple (not a type-only union) so both Python
 * and TypeScript parity tests can assert exact set and order equality.
 */
export const SCENE_KINDS = [
  'title_card',
  'stat_grid',
  'comparison',
  'screenshot',
  'derivation',
  'cta',
] as const;

export type SceneKind = (typeof SCENE_KINDS)[number];

/** One declared scene envelope projected from a validated contract. */
export type SceneDeclaration = {
  kind: SceneKind | string;
  anchor: string;
  narration_keys: string[];
  props: Record<string, unknown>;
};

/** One narration beat with optional absolute alignment timestamps in seconds. */
export type SceneScriptSegment = {
  key?: string;
  text?: string;
  start_seconds?: number | null;
  end_seconds?: number | null;
  duration_seconds?: number | null;
};

/** Static geometry measured once before playback begins. */
export type MeasuredScenePosition = {
  anchor: string;
  top: number;
  height: number;
};

/** One frame-locked scroll target derived from aligned narration cues. */
export type SceneScrollKeyframe = {
  frameStart: number;
  frameEnd: number;
  scrollY: number;
  anchor: string | null;
};

/** Inverted ownership maps built from scene-declared `narration_keys`. */
export type SceneBinding = {
  /** Narration key (exact or family) mapped to its owning scene anchor. */
  anchorByNarrationKey: Map<string, string>;
  /** Scene anchor mapped to the narration keys that scene owns. */
  keysByAnchor: Map<string, string[]>;
  /** Declaration defects. Any non-empty list must cancel the render. */
  errors: string[];
};

/** Cross-language parity report comparing two `SCENE_KINDS` lists. */
export type SceneKindsParityResult = {
  ok: boolean;
  missingInTarget: string[];
  extraInTarget: string[];
  orderMatches: boolean;
  errors: string[];
};

/** Pair of column widths used by the hidden measure mount and visible display mount. */
export type LayoutMountWidths = {
  measureColumnWidth: number;
  displayColumnWidth: number;
};

/** Audit result verifying both mounts obey `SCENE_COLUMN_WIDTH` with zero drift. */
export type WidthAuthorityAudit = {
  ok: boolean;
  expectedWidth: number;
  measureColumnWidth: number;
  displayColumnWidth: number;
  driftPx: number;
  errors: string[];
};

/** Deterministic block specification for simulating width-dependent reflow. */
export type SceneBlockSpec = {
  anchor: string;
  /** Fixed vertical chrome (padding, heading, borders, chart box) in pixels. */
  fixedHeightPx: number;
  /** Character count of wrapping prose inside the scene body. */
  bodyCharCount: number;
  /** Average horizontal character advance in pixels (default 8.5). */
  avgCharWidthPx?: number;
  /** Line height in pixels for wrapped prose (default 24). */
  lineHeightPx?: number;
  /** Bottom margin between stacked scenes in pixels (default 24). */
  gapAfterPx?: number;
};

/** Per-anchor `offsetTop` delta between measurement layout and displayed layout. */
export type AnchorDriftEntry = {
  anchor: string;
  measuredTop: number;
  renderedTop: number;
  driftPx: number;
};

/** Full document `offsetTop` drift report across all anchored scenes. */
export type OffsetTopDriftReport = {
  ok: boolean;
  maxAbsDriftPx: number;
  cumulativeDriftPx: number;
  entries: AnchorDriftEntry[];
  errors: string[];
};

/** Clamp a finite number to `[min, max]`. */
export const clampNumber = (value: number, min: number, max: number): number =>
  Math.min(max, Math.max(min, value));

/** Runtime type guard for canonical built-in `SCENE_KINDS`. */
export const isSceneKind = (value: unknown): value is SceneKind =>
  typeof value === 'string' && (SCENE_KINDS as readonly string[]).includes(value);

/**
 * Coercions for contract-declared scene props.
 *
 * Absent or wrong-typed values degrade to empty values ("render nothing")
 * rather than synthetic placeholders.
 */
export const asText = (value: unknown): string =>
  typeof value === 'string' ? value : value === null || value === undefined ? '' : String(value);

export const asFiniteNumber = (value: unknown, fallback: number): number => {
  if (typeof value === 'boolean' || value === null || value === undefined || value === '') {
    return fallback;
  }
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};

export const asTextList = (value: unknown): string[] =>
  Array.isArray(value) ? value.map(asText).filter(item => item.length > 0) : [];

export const asRecord = (value: unknown): Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};

export const asRecordList = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value)
    ? value.filter(
        (item): item is Record<string, unknown> =>
          typeof item === 'object' && item !== null && !Array.isArray(item),
      )
    : [];

/**
 * Style object for the off-screen full-height measurement mount.
 *
 * Reads `SCENE_COLUMN_WIDTH` directly with zero arithmetic so its layout
 * width cannot diverge from the visible display column.
 */
export const createMeasureContainerStyle = (): Readonly<{
  position: 'absolute';
  left: number;
  top: number;
  width: number;
  visibility: 'hidden';
  overflow: 'visible';
}> => ({
  position: 'absolute',
  left: -9999,
  top: 0,
  width: SCENE_COLUMN_WIDTH,
  visibility: 'hidden',
  overflow: 'visible',
});

/**
 * Style object for the visible scrolling display column.
 *
 * Reads `SCENE_COLUMN_WIDTH` directly with zero arithmetic so every scene
 * wraps at the exact width measured off-screen.
 */
export const createDisplayColumnStyle = (): Readonly<{
  width: number;
  flexShrink: number;
}> => ({
  width: SCENE_COLUMN_WIDTH,
  flexShrink: 0,
});

/**
 * Verify that both measure and display mounts bind to the exact column-width authority.
 */
export const auditWidthAuthority = (
  widths: LayoutMountWidths,
  expectedWidth: number = SCENE_COLUMN_WIDTH,
): WidthAuthorityAudit => {
  const errors: string[] = [];
  if (!Number.isFinite(expectedWidth) || expectedWidth <= 0) {
    errors.push(`expectedWidth must be a positive finite number; got ${String(expectedWidth)}`);
  }
  if (widths.measureColumnWidth !== expectedWidth) {
    errors.push(
      `measureColumnWidth (${widths.measureColumnWidth}) differs from width authority (${expectedWidth})`,
    );
  }
  if (widths.displayColumnWidth !== expectedWidth) {
    errors.push(
      `displayColumnWidth (${widths.displayColumnWidth}) differs from width authority (${expectedWidth})`,
    );
  }
  const driftPx = widths.measureColumnWidth - widths.displayColumnWidth;
  if (driftPx !== 0) {
    errors.push(
      `measure and display column widths differ by ${driftPx}px, causing compounding offsetTop drift`,
    );
  }
  return {
    ok: errors.length === 0,
    expectedWidth,
    measureColumnWidth: widths.measureColumnWidth,
    displayColumnWidth: widths.displayColumnWidth,
    driftPx,
    errors,
  };
};

/**
 * Simulate deterministic vertical stacking and text wrapping at a given column width.
 *
 * Used by offline verification suites to prove that divergent widths cause
 * compounding `offsetTop` drift while identical widths produce exact parity.
 */
export const measureStackedScenes = (
  blocks: readonly SceneBlockSpec[],
  columnWidth: number,
): MeasuredScenePosition[] => {
  if (!Number.isFinite(columnWidth) || columnWidth <= 0) {
    throw new RangeError(`columnWidth must be a positive finite number; got ${String(columnWidth)}`);
  }
  const positions: MeasuredScenePosition[] = [];
  let top = 0;
  for (const block of blocks) {
    const avgCharWidth = block.avgCharWidthPx ?? 8.5;
    const lineHeight = block.lineHeightPx ?? 24;
    const gapAfter = block.gapAfterPx ?? 24;
    const charsPerLine = Math.max(1, Math.floor(columnWidth / avgCharWidth));
    const lines = block.bodyCharCount > 0 ? Math.ceil(block.bodyCharCount / charsPerLine) : 0;
    const height = Math.max(0, Math.round(block.fixedHeightPx + lines * lineHeight));
    positions.push({anchor: block.anchor, top, height});
    top += height + gapAfter;
  }
  return positions;
};

/**
 * Compare measured anchor offsets against displayed anchor offsets and fail closed on drift.
 */
export const detectOffsetTopDrift = (
  measuredPositions: readonly MeasuredScenePosition[],
  renderedPositions: readonly MeasuredScenePosition[],
  tolerancePx: number = 0,
): OffsetTopDriftReport => {
  const errors: string[] = [];
  const entries: AnchorDriftEntry[] = [];
  const renderedByAnchor = new Map<string, MeasuredScenePosition>();
  for (const pos of renderedPositions) {
    renderedByAnchor.set(pos.anchor, pos);
  }

  let maxAbsDriftPx = 0;
  let cumulativeDriftPx = 0;

  for (const measured of measuredPositions) {
    const rendered = renderedByAnchor.get(measured.anchor);
    if (!rendered) {
      errors.push(`measured anchor '${measured.anchor}' is missing from rendered layout`);
      continue;
    }
    const driftPx = rendered.top - measured.top;
    const absDrift = Math.abs(driftPx);
    if (absDrift > maxAbsDriftPx) {
      maxAbsDriftPx = absDrift;
    }
    cumulativeDriftPx += absDrift;
    entries.push({
      anchor: measured.anchor,
      measuredTop: measured.top,
      renderedTop: rendered.top,
      driftPx,
    });
    if (absDrift > tolerancePx) {
      errors.push(
        `anchor '${measured.anchor}' drifted by ${driftPx}px (measured=${measured.top}, rendered=${rendered.top}, tolerance=${tolerancePx})`,
      );
    }
  }

  for (const rendered of renderedPositions) {
    if (!measuredPositions.some(m => m.anchor === rendered.anchor)) {
      errors.push(`rendered anchor '${rendered.anchor}' was never measured`);
    }
  }

  return {
    ok: errors.length === 0,
    maxAbsDriftPx,
    cumulativeDriftPx,
    entries,
    errors,
  };
};

/**
 * Compare a target runtime's `SCENE_KINDS` sequence against the canonical authority.
 */
export const checkSceneKindsParity = (
  otherKinds: readonly string[],
  canonicalKinds: readonly string[] = SCENE_KINDS,
): SceneKindsParityResult => {
  const canonicalSet = new Set(canonicalKinds);
  const otherSet = new Set(otherKinds);
  const missingInTarget = canonicalKinds.filter(kind => !otherSet.has(kind));
  const extraInTarget = otherKinds.filter(kind => !canonicalSet.has(kind));
  const orderMatches =
    otherKinds.length === canonicalKinds.length &&
    canonicalKinds.every((kind, index) => otherKinds[index] === kind);

  const errors: string[] = [];
  if (missingInTarget.length > 0) {
    errors.push(`missing scene kinds: ${missingInTarget.join(', ')}`);
  }
  if (extraInTarget.length > 0) {
    errors.push(`unexpected extra scene kinds: ${extraInTarget.join(', ')}`);
  }
  if (missingInTarget.length === 0 && extraInTarget.length === 0 && !orderMatches) {
    errors.push(
      `scene kinds order diverged: expected [${canonicalKinds.join(', ')}], got [${otherKinds.join(', ')}]`,
    );
  }

  return {
    ok: errors.length === 0,
    missingInTarget,
    extraInTarget,
    orderMatches,
    errors,
  };
};

/**
 * Extract the canonical `SCENE_KINDS` tuple literal from Python `contracts.py` source.
 */
export const extractPythonSceneKinds = (pythonSource: string): string[] => {
  const blockMatch = pythonSource.match(
    /SCENE_KINDS(?:\s*:\s*[^=]+)?\s*=\s*\(([\s\S]*?)\)/,
  );
  if (!blockMatch || blockMatch[1] === undefined) {
    throw new Error('Could not locate SCENE_KINDS tuple in Python source');
  }
  const literals = Array.from(blockMatch[1].matchAll(/['"]([^'"]+)['"]/g), m => m[1] ?? '');
  const cleaned = literals.filter(item => item.length > 0);
  if (cleaned.length === 0) {
    throw new Error('Extracted Python SCENE_KINDS tuple is empty');
  }
  return cleaned;
};

/**
 * Collapse a parameterized narration key onto its base family stem.
 *
 * Strips only trailing ASCII `_[0-9]+$` digits to match Python's
 * `narration_key_family` verbatim across Unicode edge cases.
 */
export const narrationKeyFamily = (key: string): string => String(key).replace(/_[0-9]+$/, '');

/**
 * Invert scene-owned `narration_keys` into a fail-closed `narration_key -> anchor` map.
 *
 * Every declaration defect is returned in `errors` rather than silently routed
 * to a fallback anchor. Callers must refuse to render when `errors.length > 0`.
 */
export const bindScenesToNarration = (
  scenes: readonly SceneDeclaration[],
  allowedKinds: readonly string[] = SCENE_KINDS,
): SceneBinding => {
  const errors: string[] = [];
  const anchorByNarrationKey = new Map<string, string>();
  const keysByAnchor = new Map<string, string[]>();
  const seenAnchors = new Set<string>();
  const allowedKindSet = new Set(allowedKinds);

  scenes.forEach((scene, index) => {
    const where = `scene ${index} (kind=${String(scene?.kind)}, anchor=${String(scene?.anchor)})`;

    if (!allowedKindSet.has(String(scene?.kind))) {
      errors.push(`${where}: unknown kind; declared kinds are ${allowedKinds.join(', ')}`);
    }

    const anchor = String(scene?.anchor || '').trim();
    if (!anchor) {
      errors.push(`${where}: anchor is empty, so nothing can scroll to this scene`);
    } else if (seenAnchors.has(anchor)) {
      errors.push(`${where}: anchor '${anchor}' is declared more than once`);
    } else {
      seenAnchors.add(anchor);
      keysByAnchor.set(anchor, []);
    }

    const keys = Array.isArray(scene?.narration_keys) ? scene.narration_keys : [];
    if (keys.length === 0) {
      errors.push(`${where}: owns no narration keys, so no narration can ever scroll to it`);
    }
    for (const rawKey of keys) {
      const key = String(rawKey || '').trim();
      if (!key) {
        errors.push(`${where}: declares an empty narration key`);
        continue;
      }
      const owner = anchorByNarrationKey.get(key);
      if (owner !== undefined) {
        errors.push(
          `${where}: narration key '${key}' is already owned by anchor '${owner}'; ownership must be exclusive`,
        );
        continue;
      }
      if (anchor) {
        anchorByNarrationKey.set(key, anchor);
        keysByAnchor.get(anchor)?.push(key);
      }
    }
  });

  return {anchorByNarrationKey, keysByAnchor, errors};
};

/**
 * Resolve one narration segment key to its owning scene anchor.
 *
 * Matches exact key first, then ASCII family stem. Returns `null` on a miss
 * instead of silently falling back to the top of the document.
 */
export const resolveSceneAnchor = (binding: SceneBinding, segmentKey: string): string | null => {
  const key = String(segmentKey || '').trim();
  if (!key) {
    return null;
  }
  const exact = binding.anchorByNarrationKey.get(key);
  if (exact !== undefined) {
    return exact;
  }
  const family = binding.anchorByNarrationKey.get(narrationKeyFamily(key));
  return family === undefined ? null : family;
};

/** Compute full document scroll height from measured positions plus trailing slack. */
export const computeMeasuredContentHeight = (
  positions: readonly MeasuredScenePosition[] | null,
  viewportHeight: number = SCENE_VIEWPORT_HEIGHT,
  scrollPadding: number = SCENE_SCROLL_PADDING,
): number => {
  if (positions && positions.length > 0) {
    const last = positions[positions.length - 1];
    if (last) {
      return Math.max(viewportHeight, last.top + last.height + scrollPadding);
    }
  }
  return viewportHeight + scrollPadding;
};

/** Compute maximum non-negative scroll offset for a viewport height. */
export const computeMaxScroll = (
  contentHeight: number,
  viewportHeight: number = SCENE_VIEWPORT_HEIGHT,
): number => Math.max(0, contentHeight - viewportHeight);

/** Estimate frame count for an unaligned narration segment at ~2.45 words/sec. */
export const estimateSegmentFrames = (segment: SceneScriptSegment, fps: number): number => {
  const words = String(segment.text || '')
    .trim()
    .split(/\s+/)
    .filter(token => token.length > 0).length;
  const speakingRateWordsPerSecond = 2.45;
  const speechFrames = (words / speakingRateWordsPerSecond) * fps;
  const pauseFrames = Math.max(6, Math.round(0.35 * fps));
  return Math.max(Math.round(speechFrames + pauseFrames), Math.round(0.9 * fps));
};

/**
 * Convert a narration script and static measured positions into frame-locked scroll keyframes.
 *
 * Absolute audio timestamps win whenever every segment supplies finite
 * `start_seconds < end_seconds`. Reports `unownedKeys` (always a declaration
 * defect) separately from `unmeasuredAnchors` (legitimate only while
 * `positions === null` before the initial measure pass completes).
 */
export const buildSceneScrollKeyframes = ({
  binding,
  segments,
  positions,
  maxScroll,
  fps,
  durationInFrames,
  revealPadding = SCENE_REVEAL_PADDING,
}: {
  binding: SceneBinding;
  segments: readonly SceneScriptSegment[];
  positions: readonly MeasuredScenePosition[] | null;
  maxScroll: number;
  fps: number;
  durationInFrames: number;
  revealPadding?: number;
}): {
  keyframes: SceneScrollKeyframe[];
  unownedKeys: string[];
  unmeasuredAnchors: string[];
  timingMode: 'absolute' | 'estimated' | 'empty';
} => {
  if (!Number.isFinite(fps) || fps <= 0) {
    throw new RangeError(`fps must be a positive finite number; got ${String(fps)}`);
  }
  if (!Number.isFinite(maxScroll) || maxScroll < 0) {
    throw new RangeError(`maxScroll must be a non-negative finite number; got ${String(maxScroll)}`);
  }

  const unownedKeys: string[] = [];
  const unmeasuredAnchors: string[] = [];
  if (segments.length === 0) {
    return {keyframes: [], unownedKeys, unmeasuredAnchors, timingMode: 'empty'};
  }

  const topByAnchor = new Map<string, number>();
  for (const position of positions || []) {
    topByAnchor.set(position.anchor, position.top);
  }

  const resolveScrollTarget = (
    segment: SceneScriptSegment,
  ): {scrollY: number; anchor: string | null} => {
    const rawKey = String(segment.key || '');
    const anchor = resolveSceneAnchor(binding, rawKey);
    if (anchor === null) {
      unownedKeys.push(rawKey);
      return {scrollY: 0, anchor: null};
    }
    const top = topByAnchor.get(anchor);
    if (top === undefined) {
      unmeasuredAnchors.push(anchor);
      return {scrollY: 0, anchor};
    }
    const offset = clampNumber(top - revealPadding, 0, maxScroll);
    return {
      scrollY: offset === 0 ? 0 : -offset,
      anchor,
    };
  };

  const hasAbsoluteTiming = segments.every(segment => {
    if (segment.start_seconds === null || segment.start_seconds === undefined) {
      return false;
    }
    if (segment.end_seconds === null || segment.end_seconds === undefined) {
      return false;
    }
    const start = Number(segment.start_seconds);
    const end = Number(segment.end_seconds);
    return Number.isFinite(start) && Number.isFinite(end) && end > start;
  });

  const keyframes: SceneScrollKeyframe[] = [];
  if (hasAbsoluteTiming) {
    for (const segment of segments) {
      const target = resolveScrollTarget(segment);
      keyframes.push({
        frameStart: Math.round(Number(segment.start_seconds) * fps),
        frameEnd: Math.round(Number(segment.end_seconds) * fps),
        scrollY: target.scrollY,
        anchor: target.anchor,
      });
    }
    return {keyframes, unownedKeys, unmeasuredAnchors, timingMode: 'absolute'};
  }

  const estimated = segments.map(segment => estimateSegmentFrames(segment, fps));
  const estimatedTotal = estimated.reduce((total, frames) => total + frames, 0);
  const scale = estimatedTotal > 0 ? durationInFrames / estimatedTotal : 1;
  let cursor = 0;
  segments.forEach((segment, index) => {
    const frames = Math.max(1, Math.round((estimated[index] ?? 1) * scale));
    const target = resolveScrollTarget(segment);
    keyframes.push({
      frameStart: cursor,
      frameEnd: cursor + frames,
      scrollY: target.scrollY,
      anchor: target.anchor,
    });
    cursor += frames;
  });
  return {keyframes, unownedKeys, unmeasuredAnchors, timingMode: 'estimated'};
};

/** Symmetric quadratic ease-in-out curve on `[0, 1]`. */
export const easeInOutQuad = (progress: number): number => {
  const t = clampNumber(progress, 0, 1);
  return t < 0.5 ? 2 * t * t : 1 - 2 * (1 - t) * (1 - t);
};

/**
 * Interpolate the vertical scroll offset for one frame across scroll keyframes.
 *
 * Uses symmetric quadratic ease-in-out between consecutive keyframes so scene
 * transitions move continuously without abrupt jump cuts, and clamps safely
 * outside `[0, last.frameEnd]`.
 */
export const interpolateSceneScroll = (
  frame: number,
  keyframes: readonly SceneScrollKeyframe[],
): number => {
  if (keyframes.length === 0) {
    return 0;
  }
  const first = keyframes[0];
  const last = keyframes[keyframes.length - 1];
  if (!first || !last) {
    return 0;
  }
  if (frame <= first.frameStart) {
    return first.scrollY;
  }
  const safeFrame = clampNumber(frame, 0, last.frameEnd);
  const index = keyframes.findIndex(
    (keyframe, position) =>
      safeFrame >= keyframe.frameStart &&
      (position + 1 === keyframes.length ||
        safeFrame < (keyframes[position + 1]?.frameStart ?? Number.POSITIVE_INFINITY)),
  );
  if (index < 0) {
    return last.scrollY;
  }
  const current = keyframes[index];
  if (!current) {
    return last.scrollY;
  }
  const next = keyframes[index + 1];
  if (!next) {
    return current.scrollY;
  }
  const span = Math.max(1, next.frameStart - current.frameStart);
  const progress = clampNumber((safeFrame - current.frameStart) / span, 0, 1);
  const eased = easeInOutQuad(progress);
  return current.scrollY + (next.scrollY - current.scrollY) * eased;
};
