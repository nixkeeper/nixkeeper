// What the browser keeps for the page (page/prefs.js): what's hidden, with
// several tabs open. Run: node --test tests/js/ (part of `nix flake check`,
// as checks.page).

import assert from 'node:assert/strict';
import { beforeEach, describe, test } from 'node:test';

const kept = new Map();
const storage = {
  getItem: (key) => kept.get(key) ?? null,
  setItem: (key, value) => kept.set(key, value),
  removeItem: (key) => kept.delete(key),
};
globalThis.localStorage = storage;

const { hiddenPackages, hidePackage, hidesIn, isHidden, pruneHidden } = await import(
  '../../page/prefs.js'
);
const { outdated } = await import('./helpers.mjs');

// Each tab reads the storage when it opens.
const openTab = () => hidesIn('hidden');
const saved = () => JSON.parse(kept.get('hidden') || '{}');

beforeEach(() => {
  kept.clear();
  globalThis.localStorage = storage;
});

describe('hidden in one tab', () => {
  test('a tab opened later has it', () => {
    openTab().hide('one', 'v1');
    assert.equal(openTab().get('one'), 'v1');
  });

  test('a tab open since before adds to it, not over it', () => {
    const [a, b] = [openTab(), openTab()];
    a.hide('one', 'v1');
    b.hide('two', 'v1');
    assert.deepEqual(saved(), { one: 'v1', two: 'v1' });
    a.show('one');
    assert.deepEqual(saved(), { two: 'v1' });
    b.reload(); // as when the browser says the storage changed
    assert.equal(b.get('one'), undefined);
  });

  test('the last one shown again: nothing kept', () => {
    const tab = openTab();
    tab.hide('one', 'v1');
    tab.show('one');
    assert.equal(kept.has('hidden'), false);
  });
});

describe('what changed since it was hidden', () => {
  test('dropped, the rest kept', () => {
    openTab().hide('one', 'v1');
    openTab().hide('two', 'v1');
    openTab().prune(['one', 'three']);
    assert.deepEqual(saved(), { two: 'v1' });
  });

  test("not by a tab with older data than the hide's", () => {
    openTab().hide('one', 'v1');
    const old = openTab();
    openTab().hide('one', 'v2');
    old.prune(['one']);
    old.reload();
    old.prune(['one']);
    assert.deepEqual(saved(), { one: 'v2' });
  });
});

describe('without storage', () => {
  test('hidden until the page is left', () => {
    const blocked = () => {
      throw new Error('blocked');
    };
    globalThis.localStorage = { getItem: blocked, setItem: blocked, removeItem: blocked };
    const tab = openTab();
    tab.hide('one', 'v1');
    tab.reload();
    assert.equal(tab.get('one'), 'v1');
  });

  test('nor lost when it can be read but not written', () => {
    globalThis.localStorage = {
      ...storage,
      setItem: () => {
        throw new Error('full');
      },
    };
    const tab = openTab();
    tab.hide('one', 'v1');
    tab.hide('two', 'v1');
    assert.equal(tab.get('one'), 'v1');
  });

  test("written once it can be, with the other tabs' since", () => {
    openTab().hide('zero', 'v1');
    const [a, b] = [openTab(), openTab()];
    globalThis.localStorage = {
      ...storage,
      setItem: () => {
        throw new Error('full');
      },
      removeItem: () => {
        throw new Error('full');
      },
    };
    a.hide('one', 'v1');
    a.show('zero');
    globalThis.localStorage = storage;
    b.hide('two', 'v1');
    a.hide('three', 'v1');
    assert.deepEqual(saved(), { one: 'v1', two: 'v1', three: 'v1' });
  });

  test('something else stored there: nothing hidden', () => {
    kept.set('hidden', 'not JSON');
    assert.equal(openTab().get('one'), undefined);
  });
});

describe('a package', () => {
  test('hidden until what it needs attention for changes', () => {
    const p = outdated({ name: 'juce' });
    assert.equal(isHidden(p), false);
    hidePackage(p);
    assert.equal(isHidden(p), true);
    const newer = outdated({ name: 'juce', refVersion: '1.2' });
    assert.equal(isHidden(newer), false);
    pruneHidden([newer]);
    assert.equal(hiddenPackages.get('juce'), undefined);
  });
});
