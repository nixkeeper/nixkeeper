// A package's panel (page/package-view.js): the parts that are HTML from a
// package (filling the panel itself needs a page). Run: node --test
// tests/js/ (part of `nix flake check`, as checks.page).

import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import {
  fillUpdate,
  hideButton,
  queueHtml,
  stagingNextBlockedNote,
} from '../../page/package-view.js';
import { store } from '../../page/store.js';

// The visible text of some HTML, its tags removed until none is left.
const text = (markup) => {
  let out = String(markup);
  for (let was = null; was !== out; ) {
    was = out;
    out = out.replace(/<[^>]*>/g, '');
  }
  return out.replace(/&#39;/g, "'").replace(/\s+/g, ' ').trim();
};

describe('hideButton', () => {
  test('only with something to hide, or hidden already', () => {
    assert.equal(String(hideButton(false, false)), '');
    assert.equal(text(hideButton(false, true)), 'Hide until it changes');
    assert.equal(text(hideButton(true, false)), 'Show it again');
  });
});

describe('stagingNextBlockedNote', () => {
  // A build stopped on staging-next by a failing dependency, one nixkeeper
  // has a row for (linked) and one it hasn't.
  const pkg = {
    stagingNextBlockedBy: {
      eval: 1830329,
      builds: [{ system: 'x86_64-linux', by: [{ name: 'libfoo', row: true }, { name: 'source' }] }],
    },
  };
  test("the blockers, a package linked by the page's address for it", () => {
    const [note] = stagingNextBlockedNote(pkg, (name) => `/?pkg=${name}`);
    assert.match(String(note), /href="\/\?pkg=libfoo" data-scope-pkg="libfoo">libfoo<\/a>/);
    assert.doesNotMatch(String(note), /pkg=source/);
    assert.match(
      text(note),
      /its build \(x86_64-linux\) is stopped by libfoo, source, failing there/,
    );
  });
  test('nothing for a package not stopped there', () => {
    assert.deepEqual(
      stagingNextBlockedNote({}, () => ''),
      [],
    );
  });
});

describe('queueHtml', () => {
  test("only when the bot's queue is read", () => {
    store.sources = null;
    assert.equal(String(queueHtml({ name: 'p' })), '');
    store.sources = { queue: { used: true } };
    assert.match(text(queueHtml({ name: 'p' })), /Not in nixpkgs-update's queue ↗/);
    store.sources = null;
  });
});

describe('fillUpdate', () => {
  test("the bot's attempt, from its logs, written escaped", () => {
    // Text from the data, in the three fields a failed attempt's panel shows
    // (setHtml): each one escaped, none left out.
    const bad = '<script>alert(1)</script>';
    const el = {};
    fillUpdate(
      {
        name: 'p',
        nixVersion: '1.0',
        update: {
          outcome: 'failed',
          date: '2026-10-01',
          from: bad,
          to: bad,
          excerpt: [bad],
          log: 'https://nixpkgs-update-logs.nix-community.org/p/2026-10-01.log',
        },
      },
      el,
    );
    assert.ok(!el.innerHTML.includes('<script>'));
    assert.equal(el.innerHTML.split('&lt;script&gt;alert(1)&lt;/script&gt;').length - 1, 3);
  });

  test('the packages that failed to build with its update PR', () => {
    const panel = (failedBuilds) => {
      const el = {};
      fillUpdate(
        {
          name: 'p',
          openPR: {
            number: 7,
            url: 'https://github.com/NixOS/nixpkgs/pull/7',
            facts: { failedBuilds },
          },
          update: {
            outcome: 'prOpened',
            pr: 7,
            date: '2026-10-01',
            log: 'https://nixpkgs-update-logs.nixos.org/p/2026-10-01.log',
          },
        },
        el,
        { pkgHref: (name) => `/?pkg=${name}` },
      );
      return el.innerHTML;
    };
    store.community = true;
    const some = panel({
      count: 24,
      onMaster: 1,
      packages: [
        { name: 'kitty', row: 'kitty' },
        { name: 'heroic-unwrapped', row: 'heroic' },
        { name: 'tests.p' },
        { name: 'old', onMaster: true },
      ],
    });
    store.community = false;
    assert.match(some, /href="\/\?pkg=kitty"/);
    // Its row's address, its own name.
    assert.match(some, /href="\/\?pkg=heroic" data-scope-pkg="heroic">heroic-unwrapped<\/a>/);
    assert.doesNotMatch(some, /pkg=tests\.p/);
    assert.match(
      text(some),
      /kitty, heroic-unwrapped, tests\.p, old \(fails on master too\) and 20 more\./,
    );
    assert.match(text(some), /Those that fail on master too may not be the update's fault/);
    const anyway = panel({ count: 1, onMaster: 1, packages: [{ name: 'old', onMaster: true }] });
    assert.match(text(anyway), /None builds on master either/);
    assert.doesNotMatch(text(panel({ count: 1, packages: [{ name: 'kitty' }] })), /master/);
    assert.match(some, /Failed to build with PR #7/);
    assert.doesNotMatch(panel(undefined), /Failed to build with PR/);
  });

  test('the packages that failed to build, with no attempt read', () => {
    const pkg = {
      name: 'p',
      openPR: {
        number: 7,
        url: 'https://github.com/NixOS/nixpkgs/pull/7',
        facts: { failedBuilds: { count: 1, packages: [{ name: 'kitty' }] } },
      },
    };
    store.sources = { queue: { used: true } };
    for (const [extra, says] of [
      [{}, /Not tried/],
      [{ unread: ['update'] }, /Not read on the last sync/],
    ]) {
      const el = {};
      fillUpdate({ ...pkg, ...extra }, el, { pkgHref: () => null });
      assert.match(text(el.innerHTML), says);
      assert.match(
        text(el.innerHTML),
        /Failed to build with PR #7 kitty\..*nixpkgs-update's queue/,
      );
    }
    store.sources = null;
  });

  test("an ignored attempt's reason, from the rule, written escaped", () => {
    const bad = '<script>alert(1)</script>';
    const el = {};
    fillUpdate(
      {
        name: 'p',
        nixVersion: '1.0',
        update: {
          outcome: 'superseded',
          supersededOutcome: 'failed',
          supersededOn: 'ignored',
          date: '2026-10-01',
          from: '1.0',
          to: '2.0',
          reason: bad,
          log: 'https://nixpkgs-update-logs.nix-community.org/p/2026-10-01.log',
        },
      },
      el,
    );
    assert.ok(!el.innerHTML.includes('<script>'));
    assert.equal(el.innerHTML.split('&lt;script&gt;alert(1)&lt;/script&gt;').length - 1, 1);
  });
});
