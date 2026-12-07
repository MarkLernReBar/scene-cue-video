import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {dirname, resolve} from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';

import {
  SCENE_COLUMN_WIDTH,
  SCENE_KINDS,
  SCENE_REVEAL_PADDING,
  SCENE_SCROLL_PADDING,
  SCENE_VIEWPORT_HEIGHT,
  asFiniteNumber,
  asRecord,
  asRecordList,
  asText,
  asTextList,
  auditWidthAuthority,
  bindScenesToNarration,
  buildSceneScrollKeyframes,
  checkSceneKindsParity,
  computeMaxScroll,
  computeMeasuredContentHeight,
  createDisplayColumnStyle,
  createMeasureContainerStyle,
  detectOffsetTopDrift,
  easeInOutQuad,
  extractPythonSceneKinds,
  interpolateSceneScroll,
  isSceneKind,
  measureStackedScenes,
  narrationKeyFamily,
  resolveSceneAnchor,
} from '../src/sceneMeasurement.ts';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const REPO_ROOT = resolve(__dirname, '..', '..');

const SAMPLE_BLOCKS = [
  {anchor: 'hero', fixedHeightPx: 180, bodyCharCount: 220},
  {anchor: 'metrics', fixedHeightPx: 260, bodyCharCount: 480},
  {anchor: 'comparison', fixedHeightPx: 320, bodyCharCount: 640},
  {anchor: 'derivation', fixedHeightPx: 240, bodyCharCount: 520},
  {anchor: 'cta', fixedHeightPx: 160, bodyCharCount: 190},
];

const SAMPLE_SCENES = [
  {kind: 'title_card', anchor: 'hero', narration_keys: ['intro'], props: {}},
  {kind: 'stat_grid', anchor: 'metrics', narration_keys: ['kpi_summary'], props: {}},
  {kind: 'comparison', anchor: 'comparison', narration_keys: ['recommendation'], props: {}},
  {kind: 'derivation', anchor: 'derivation', narration_keys: ['property_1', 'property'], props: {}},
  {kind: 'cta', anchor: 'cta', narration_keys: ['closing'], props: {}},
];

test('single column width authority binds measure and display mounts identically', () => {
  const measureStyle = createMeasureContainerStyle();
  const displayStyle = createDisplayColumnStyle();

  assert.equal(SCENE_COLUMN_WIDTH, 1052);
  assert.equal(measureStyle.width, SCENE_COLUMN_WIDTH);
  assert.equal(displayStyle.width, SCENE_COLUMN_WIDTH);

  const okAudit = auditWidthAuthority({
    measureColumnWidth: measureStyle.width,
    displayColumnWidth: displayStyle.width,
  });
  assert.equal(okAudit.ok, true);
  assert.equal(okAudit.driftPx, 0);
  assert.deepEqual(okAudit.errors, []);

  // Classic incumbent bug: measuring at 1760px (1920 - 80 - 80) while displaying at 1052px.
  const brokenAudit = auditWidthAuthority({
    measureColumnWidth: 1760,
    displayColumnWidth: SCENE_COLUMN_WIDTH,
  });
  assert.equal(brokenAudit.ok, false);
  assert.equal(brokenAudit.driftPx, 708);
  assert.ok(brokenAudit.errors.some(msg => msg.includes('compounding offsetTop drift')));
});

test('offsetTop drift is strictly zero when both mounts use SCENE_COLUMN_WIDTH and compounds when widths diverge', () => {
  const measuredUnified = measureStackedScenes(SAMPLE_BLOCKS, SCENE_COLUMN_WIDTH);
  const renderedUnified = measureStackedScenes(SAMPLE_BLOCKS, SCENE_COLUMN_WIDTH);

  const zeroDrift = detectOffsetTopDrift(measuredUnified, renderedUnified, 0);
  assert.equal(zeroDrift.ok, true);
  assert.equal(zeroDrift.maxAbsDriftPx, 0);
  assert.equal(zeroDrift.cumulativeDriftPx, 0);
  assert.deepEqual(zeroDrift.errors, []);

  // Divergent width: measure in 1760px container, render in 1052px column.
  const measuredTooWide = measureStackedScenes(SAMPLE_BLOCKS, 1760);
  const driftReport = detectOffsetTopDrift(measuredTooWide, renderedUnified, 0);
  assert.equal(driftReport.ok, false);
  assert.ok(driftReport.maxAbsDriftPx > 0);
  // Drift starts at 0 for anchor 0 and compounds strictly downward on later scenes.
  assert.equal(driftReport.entries[0].driftPx, 0);
  assert.ok(driftReport.entries[4].driftPx > driftReport.entries[2].driftPx);
  assert.ok(driftReport.entries[2].driftPx > driftReport.entries[1].driftPx);
});

test('cross-language SCENE_KINDS parity matches Python contracts.py exactly', () => {
  const contractsPath = resolve(REPO_ROOT, 'src', 'scene_cue_video', 'contracts.py');
  const pythonSource = readFileSync(contractsPath, 'utf8');
  const pythonKinds = extractPythonSceneKinds(pythonSource);

  const parity = checkSceneKindsParity(pythonKinds, SCENE_KINDS);
  assert.equal(parity.ok, true, `SCENE_KINDS drift: ${parity.errors.join('; ')}`);
  assert.equal(parity.orderMatches, true);
  assert.deepEqual(parity.missingInTarget, []);
  assert.deepEqual(parity.extraInTarget, []);
  for (const kind of pythonKinds) {
    assert.equal(isSceneKind(kind), true);
  }
  assert.equal(isSceneKind('nonexistent_scene'), false);
});

test('checkSceneKindsParity detects missing, extra, and reordered kinds', () => {
  const missing = checkSceneKindsParity(SCENE_KINDS.slice(0, -1));
  assert.equal(missing.ok, false);
  assert.deepEqual(missing.missingInTarget, ['cta']);

  const extra = checkSceneKindsParity([...SCENE_KINDS, 'rogue_card']);
  assert.equal(extra.ok, false);
  assert.deepEqual(extra.extraInTarget, ['rogue_card']);

  const reordered = checkSceneKindsParity([...SCENE_KINDS].reverse());
  assert.equal(reordered.ok, false);
  assert.equal(reordered.orderMatches, false);
  assert.ok(reordered.errors[0].includes('order diverged'));
});

test('scene-owned narration_keys inversion resolves exact then ASCII family and returns null on misses', () => {
  const binding = bindScenesToNarration(SAMPLE_SCENES);
  assert.deepEqual(binding.errors, []);

  // Exact match wins before family stripping.
  assert.equal(resolveSceneAnchor(binding, 'intro'), 'hero');
  assert.equal(resolveSceneAnchor(binding, 'property_1'), 'derivation');
  // Family match strips trailing ASCII digits.
  assert.equal(resolveSceneAnchor(binding, 'recommendation_1'), 'comparison');
  assert.equal(resolveSceneAnchor(binding, 'recommendation_42'), 'comparison');
  // Unicode superscript digit must NOT be stripped (matches Python narration_key_family).
  assert.equal(narrationKeyFamily('recommendation_\u00b2'), 'recommendation_\u00b2');
  assert.equal(resolveSceneAnchor(binding, 'recommendation_\u00b2'), null);
  // Unknown key returns null rather than falling back to 'header' or index 0.
  assert.equal(resolveSceneAnchor(binding, 'unowned_segment'), null);
  assert.equal(resolveSceneAnchor(binding, ''), null);
  assert.deepEqual(binding.keysByAnchor.get('derivation'), ['property_1', 'property']);
});

test('bindScenesToNarration reports every declaration defect instead of falling back', () => {
  const broken = [
    {kind: 'unknown_kind', anchor: 'a', narration_keys: ['intro'], props: {}},
    {kind: 'title_card', anchor: 'a', narration_keys: ['intro'], props: {}},
    {kind: 'cta', anchor: '   ', narration_keys: [], props: {}},
    {kind: 'stat_grid', anchor: 'b', narration_keys: ['  '], props: {}},
  ];
  const binding = bindScenesToNarration(broken);
  assert.ok(binding.errors.some(e => e.includes('unknown kind')));
  assert.ok(binding.errors.some(e => e.includes('declared more than once')));
  assert.ok(binding.errors.some(e => e.includes('already owned by anchor')));
  assert.ok(binding.errors.some(e => e.includes('anchor is empty')));
  assert.ok(binding.errors.some(e => e.includes('owns no narration keys')));
  assert.ok(binding.errors.some(e => e.includes('empty narration key')));
});

test('buildSceneScrollKeyframes separates unownedKeys from pre-measurement unmeasuredAnchors', () => {
  const binding = bindScenesToNarration(SAMPLE_SCENES);
  const segments = [
    {key: 'intro', text: 'Welcome', start_seconds: 0.0, end_seconds: 2.0},
    {key: 'missing_key', text: 'Oops', start_seconds: 2.0, end_seconds: 4.0},
  ];

  // Before first measurement pass (`positions: null`): 'hero' is unmeasured (not unowned).
  const preMeasure = buildSceneScrollKeyframes({
    binding,
    segments,
    positions: null,
    maxScroll: 2000,
    fps: 30,
    durationInFrames: 120,
  });
  assert.equal(preMeasure.timingMode, 'absolute');
  assert.deepEqual(preMeasure.unownedKeys, ['missing_key']);
  assert.deepEqual(preMeasure.unmeasuredAnchors, ['hero']);

  // After measurement completes: zero unmeasured anchors for owned scenes.
  const positions = measureStackedScenes(SAMPLE_BLOCKS, SCENE_COLUMN_WIDTH);
  const contentHeight = computeMeasuredContentHeight(
    positions,
    SCENE_VIEWPORT_HEIGHT,
    SCENE_SCROLL_PADDING,
  );
  const maxScroll = computeMaxScroll(contentHeight, SCENE_VIEWPORT_HEIGHT);
  const postMeasure = buildSceneScrollKeyframes({
    binding,
    segments: [
      {key: 'intro', start_seconds: 0.0, end_seconds: 2.0},
      {key: 'kpi_summary', start_seconds: 2.0, end_seconds: 5.0},
      {key: 'recommendation_1', start_seconds: 5.0, end_seconds: 8.0},
      {key: 'closing', start_seconds: 8.0, end_seconds: 10.0},
    ],
    positions,
    maxScroll,
    fps: 30,
    durationInFrames: 300,
  });
  assert.deepEqual(postMeasure.unownedKeys, []);
  assert.deepEqual(postMeasure.unmeasuredAnchors, []);
  assert.equal(postMeasure.keyframes.length, 4);
  assert.equal(postMeasure.keyframes[0].frameStart, 0);
  assert.equal(postMeasure.keyframes[0].scrollY, 0);
  assert.equal(
    postMeasure.keyframes[1].scrollY,
    -(positions[1].top - SCENE_REVEAL_PADDING),
  );
});

test('interpolateSceneScroll applies symmetric quadratic easing with exact frame-locked endpoints', () => {
  const keyframes = [
    {frameStart: 0, frameEnd: 60, scrollY: 0, anchor: 'hero'},
    {frameStart: 60, frameEnd: 120, scrollY: -400, anchor: 'metrics'},
    {frameStart: 120, frameEnd: 180, scrollY: -1000, anchor: 'cta'},
  ];

  // Exact endpoints and clamping outside range.
  assert.equal(interpolateSceneScroll(-10, keyframes), 0);
  assert.equal(interpolateSceneScroll(0, keyframes), 0);
  assert.equal(interpolateSceneScroll(60, keyframes), -400);
  assert.equal(interpolateSceneScroll(120, keyframes), -1000);
  assert.equal(interpolateSceneScroll(250, keyframes), -1000);

  // Symmetric quadratic ease-in-out curve on [0, 60] from 0 to -400:
  // t = 0.25 -> ease = 0.125 -> -50
  // t = 0.50 -> ease = 0.500 -> -200
  // t = 0.75 -> ease = 0.875 -> -350
  assert.equal(easeInOutQuad(0.25), 0.125);
  assert.equal(easeInOutQuad(0.5), 0.5);
  assert.equal(easeInOutQuad(0.75), 0.875);
  assert.equal(interpolateSceneScroll(15, keyframes), -50);
  assert.equal(interpolateSceneScroll(30, keyframes), -200);
  assert.equal(interpolateSceneScroll(45, keyframes), -350);

  // Monotonically non-increasing scrollY (scrolling downward) across every integer frame.
  let previous = interpolateSceneScroll(0, keyframes);
  for (let frame = 1; frame <= 180; frame += 1) {
    const current = interpolateSceneScroll(frame, keyframes);
    assert.ok(
      current <= previous,
      `scroll reversed at frame ${frame}: ${current} > ${previous}`,
    );
    previous = current;
  }
});

test('buildSceneScrollKeyframes falls back to duration-scaled word estimates when timestamps are absent', () => {
  const binding = bindScenesToNarration(SAMPLE_SCENES);
  const positions = measureStackedScenes(SAMPLE_BLOCKS, SCENE_COLUMN_WIDTH);
  const result = buildSceneScrollKeyframes({
    binding,
    segments: [
      {key: 'intro', text: 'Short opening sentence.'},
      {key: 'closing', text: 'Final call to action with clear next steps for the team.'},
    ],
    positions,
    maxScroll: 2000,
    fps: 30,
    durationInFrames: 180,
  });

  assert.equal(result.timingMode, 'estimated');
  assert.deepEqual(result.unownedKeys, []);
  assert.deepEqual(result.unmeasuredAnchors, []);
  assert.equal(result.keyframes[0].frameStart, 0);
  assert.equal(result.keyframes[1].frameStart, result.keyframes[0].frameEnd);
  assert.ok(result.keyframes[1].frameEnd > result.keyframes[1].frameStart);
});

test('prop coercions degrade absent or mistyped values to empty without synthetic placeholders', () => {
  assert.equal(asText(undefined), '');
  assert.equal(asText(null), '');
  assert.equal(asText(42), '42');
  assert.equal(asFiniteNumber('12.5', 0), 12.5);
  assert.equal(asFiniteNumber('', 7), 7);
  assert.equal(asFiniteNumber(true, 7), 7);
  assert.equal(asFiniteNumber(Number.NaN, 7), 7);
  assert.deepEqual(asTextList(['a', '', null, 5]), ['a', '5']);
  assert.deepEqual(asRecord({x: 1}), {x: 1});
  assert.deepEqual(asRecord(['not', 'an', 'object']), {});
  assert.deepEqual(asRecordList([{a: 1}, null, ['arr'], {b: 2}]), [{a: 1}, {b: 2}]);
});
