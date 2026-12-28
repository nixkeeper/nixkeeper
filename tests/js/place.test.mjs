// The reader's place in the list, kept when a package is hidden.
// Run: node --test tests/js/ (part of `nix flake check`, as checks.page).

import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { heldName, scrollToHold } from '../../page/place.js';

describe('the row held in the place of a hidden one', () => {
  const before = ['a', 'b', 'c', 'd'];

  test('the next one', () => {
    assert.equal(heldName(before, 'b', ['a', 'c', 'd']), 'c');
  });

  test('the next still shown, when others went too', () => {
    assert.equal(heldName(before, 'b', ['a', 'd', 'e']), 'd');
  });

  test('the one before, after the last', () => {
    assert.equal(heldName(before, 'd', ['a', 'b', 'c']), 'c');
  });

  test("the next page's first, moved up into the place of the last", () => {
    assert.equal(heldName(before, 'd', ['a', 'b', 'c', 'e']), 'e');
  });

  test('itself, while hidden ones are shown', () => {
    assert.equal(heldName(before, 'b', before), 'b');
  });

  test('the last one of the page before, after the last page with only it', () => {
    assert.equal(heldName(['e'], 'e', before), 'd');
  });

  test('none, when none is left or it was not in the list', () => {
    assert.equal(heldName(before, 'b', []), null);
    assert.equal(heldName(before, 'x', before), null);
  });
});

describe('the scroll that holds it', () => {
  test('to where the other was', () => {
    assert.equal(scrollToHold(-800, 300, 120), -1100);
    assert.equal(scrollToHold(300, 300, 120), 0);
  });

  test("below what's stuck at the top, when the other's top was above it", () => {
    assert.equal(scrollToHold(500, -900, 120), 380);
  });
});
