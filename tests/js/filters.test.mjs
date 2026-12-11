// What the list keeps (page/filters.js): the tiles' filters, the refines,
// the platforms, and the list worked out and put in order. Run: node --test
// tests/js/ (part of `nix flake check`, as checks.page).

import assert from 'node:assert/strict';
import { beforeEach, describe, test } from 'node:test';

const search = { value: '' };
globalThis.document = { getElementById: () => search };
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };

const {
  currentFiltered,
  FILTERS,
  filtering,
  heldBackCounts,
  heldBackShown,
  inList,
  inPlatform,
  listed,
  sortedList,
} = await import('../../page/filters.js');
const { readState, state } = await import('../../page/state.js');
const { KNOWN } = await import('../../page/filters.js');
const { store } = await import('../../page/store.js');

// A package: up to date, or outdated, or failing to build on a system.
const pkg = (name, fields = {}) => ({ name, nixStatus: 'newest', ...fields });
const outdated = (name, fields = {}) =>
  pkg(name, { nixStatus: 'outdated', nixVersion: '1.0', refVersion: '1.1', ...fields });
const failing = (name, system, fields = {}) =>
  pkg(name, { builds: [{ system, status: 'failed', build: 1 }], ...fields });

// The state an address says, as the page reads it.
const at = (query) => {
  Object.assign(state, readState(new URLSearchParams(query), KNOWN).state);
  search.value = '';
};
beforeEach(() => at(''));

describe("the tiles' filters", () => {
  test('outdated and build failures', () => {
    assert.equal(FILTERS.warn.test(outdated('a')), true);
    assert.equal(FILTERS.warn.test(pkg('b')), false);
    assert.equal(FILTERS.builds.test(failing('c', 'x86_64-linux')), true);
    assert.equal(FILTERS.builds.test(pkg('d')), false);
  });
  test('build failures on the platform picked', () => {
    at('?platform=darwin');
    assert.equal(FILTERS.builds.test(failing('c', 'x86_64-linux')), false);
    assert.equal(FILTERS.builds.test(failing('c', 'aarch64-darwin')), true);
  });
});

describe('what a list keeps', () => {
  test('a list from package-lists/, by its name', () => {
    at('?list=gaming-team');
    assert.equal(inList(pkg('a', { lists: ['gaming-team'] })), true);
    assert.equal(inList(pkg('b', { lists: ['maintained'] })), false);
  });
  test('a platform: the packages available there', () => {
    at('?platform=linux');
    assert.equal(inPlatform(pkg('a', { platforms: { linux: true } })), true);
    assert.equal(inPlatform(pkg('b', { platforms: { darwin: true } })), false);
  });
});

describe('the list worked out', () => {
  test("the tile's packages, what the facets count over kept", () => {
    store.packages = [outdated('b'), pkg('a'), outdated('c')];
    at('?filter=outdated&sort=az');
    assert.deepEqual(
      currentFiltered().map((p) => p.name),
      ['b', 'c'],
    );
    assert.deepEqual(
      filtering.facetBase.map((p) => p.name),
      ['b', 'c'],
    );
  });
  test('by name, either way', () => {
    at('?sort=az');
    const list = [pkg('a'), pkg('b')];
    assert.deepEqual(
      sortedList(list, -1).map((p) => p.name),
      ['b', 'a'],
    );
  });
});

describe('the dependencies holding the list back', () => {
  // QuickCheck holds a back on Linux and b on Darwin; base holds a back too.
  const held = (name, system, needs) =>
    pkg(name, {
      set: 'haskellPackages',
      platforms: { linux: true, darwin: true },
      builds: [{ system, status: 'failed', build: 1, needs }],
    });
  const packages = () => [
    held('a', 'x86_64-linux', ['QuickCheck', 'base']),
    held('b', 'aarch64-darwin', ['QuickCheck']),
    pkg('c', { set: 'haskellPackages' }),
  ];
  test('counted over what the list shows, on the platform picked', () => {
    store.packages = packages();
    at('?set=haskellPackages');
    assert.deepEqual(heldBackCounts(), [
      ['QuickCheck', 2],
      ['base', 1],
    ]);
    at('?set=haskellPackages&platform=darwin');
    assert.deepEqual(heldBackCounts(), [['QuickCheck', 1]]);
  });
  test('needs: itself left out of the counts, not of the list', () => {
    store.packages = packages();
    at('?set=haskellPackages&needs=base');
    assert.deepEqual(
      currentFiltered().map((p) => p.name),
      ['a'],
    );
    assert.deepEqual(heldBackCounts(), [
      ['QuickCheck', 2],
      ['base', 1],
    ]);
    assert.equal(listed(store.packages[1], ''), false);
    assert.equal(listed(store.packages[1], '', { needs: false }), true);
  });
});

describe('the dependencies shown', () => {
  const counts = [
    ['base', 62],
    ['QuickCheck', 37],
    ['time', 22],
  ];
  test('the first ones, and the one picked after them with its own count', () => {
    assert.deepEqual(heldBackShown(counts, null, 2), counts.slice(0, 2));
    assert.deepEqual(heldBackShown(counts, 'QuickCheck', 2), counts.slice(0, 2));
    assert.deepEqual(heldBackShown(counts, 'time', 2), [...counts.slice(0, 2), ['time', 22]]);
    assert.deepEqual(heldBackShown(counts, 'zlib', 2), [...counts.slice(0, 2), ['zlib', 0]]);
  });
});

describe('marked broken, on the platform picked', () => {
  // Broken on Linux only (broken = isLinux), and building on Darwin; broken
  // on Darwin; and meta.broken alone, with no Hydra job saying where.
  const linuxOnly = pkg('cargo-dephell', {
    markedBroken: true,
    platforms: { linux: true, darwin: true },
    builds: [
      { system: 'x86_64-linux', status: 'broken' },
      { system: 'aarch64-darwin', status: 'ok' },
    ],
  });
  // broken = isDarwin: the package index (x86_64-linux's) doesn't say so.
  const darwin = pkg('ete', {
    markedBroken: false,
    platforms: { linux: true, darwin: true },
    builds: [
      { system: 'x86_64-linux', status: 'ok' },
      { system: 'aarch64-darwin', status: 'broken' },
    ],
  });
  const noJob = pkg('agdaPackages.iowa-stdlib', { markedBroken: true, builds: [] });
  const broken = (p) => FILTERS.broken.test(p);
  test('with none picked, anywhere', () => {
    at('');
    assert.deepEqual([linuxOnly, darwin, noJob].map(broken), [true, true, true]);
  });
  test('on Darwin, only where nixpkgs marks it broken there', () => {
    at('?platform=darwin');
    assert.deepEqual([linuxOnly, darwin, noJob].map(broken), [false, true, false]);
    // meta.broken alone is the package index's, x86_64-linux's: there too.
    at('?platform=linux');
    assert.deepEqual([linuxOnly, darwin, noJob].map(broken), [true, false, true]);
    at('?platform=x86_64-linux');
    assert.equal(broken(noJob), true);
    at('?platform=aarch64-linux');
    assert.equal(broken(noJob), false);
    // Whatever the builds: one unknown (a failed lookup), or another
    // attribute's that built.
    at('?platform=linux');
    for (const status of ['unknown', 'ok']) {
      const built = { ...noJob, builds: [{ system: 'x86_64-linux', status }] };
      assert.equal(broken(built), true, status);
    }
  });
  test('brokenOn says where, with no Hydra job', () => {
    // hydraPlatforms = [] and broken = isDarwin: no build, the index not
    // marking it; nixpkgs' evaluation does.
    const haskell = pkg('haskellPackages.x', { builds: [], brokenOn: ['aarch64-darwin'] });
    at('');
    assert.equal(broken(haskell), true);
    at('?platform=darwin');
    assert.equal(broken(haskell), true);
    at('?platform=linux');
    assert.equal(broken(haskell), false);
  });
  test("in the Marked broken view, a platform keeps that platform's", () => {
    store.shownView = 'views/broken.json';
    try {
      at('?view=broken&platform=darwin');
      assert.deepEqual([linuxOnly, darwin, noJob].map(inPlatform), [false, true, false]);
    } finally {
      store.shownView = null;
    }
  });
});
