// A maintainer's or team's page (page/maintainer-view.js): You can merge
// these, Can be closed, the page of every maintainer. Run: node --test
// tests/js/ (part of `nix flake check`, as checks.page).

import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

globalThis.location = { pathname: '/', search: '', href: 'https://nixkeeper.test/' };
const kept = new Map();
globalThis.localStorage = {
  getItem: (key) => kept.get(key) ?? null,
  setItem: (key, value) => kept.set(key, value),
  removeItem: (key) => kept.delete(key),
};

const {
  closeHtml,
  hiddenPrs,
  isPrHidden,
  listedPr,
  maintainerItem,
  maintainerView,
  mergeHtml,
  pruneHiddenPrs,
} = await import('../../page/maintainer-view.js');
const { prPrint } = await import('../../page/status.js');
const { store } = await import('../../page/store.js');

// The visible text of some HTML, its tags removed until none is left.
const text = (markup) => {
  let out = String(markup);
  for (let was = null; was !== out; ) {
    was = out;
    out = out.replace(/<[^>]*>/g, '');
  }
  return out.replace(/&#39;/g, "'").replace(/&gt;/g, '>').replace(/\s+/g, ' ').trim();
};

describe('You can merge these', () => {
  const pr = (n, author, who) => ({
    number: n,
    title: `pkg${n}: 1 -> 2`,
    author,
    who,
    packages: [`pkg${n}`],
    created: '2026-10-20T00:00:00Z',
  });
  test('only on a maintainer or team page, loading the PRs first', () => {
    let asked = 0;
    store.mergeList = null;
    assert.equal(String(mergeHtml('views/attention.json', null, () => asked++)), '');
    assert.equal(String(mergeHtml('views/maintainer/alice.json', 'alice', () => asked++)), '');
    assert.equal(asked, 1);
  });
  test('their own PR first, then the others they can merge, the first few', () => {
    store.mergeList = [
      pr(1, 'bob', ['alice']),
      pr(2, 'alice', ['alice']),
      pr(3, 'carol', ['dave']),
    ];
    const said = text(mergeHtml('views/maintainer/alice.json', 'alice', () => {}));
    assert.match(said, /You can merge these 2 PRs/);
    assert.ok(said.indexOf('pkg2: 1 -> 2') < said.indexOf('pkg1: 1 -> 2'));
    assert.doesNotMatch(said, /pkg3/);
    assert.match(said, /your own PR/);
    assert.equal(maintainerView.mergeAll, false);
  });
  test('the packages that failed to build with an update', () => {
    const said = (failedBuilds) => {
      store.mergeList = [{ ...pr(1, 'r-ryantm', ['alice']), failedBuilds }];
      return String(mergeHtml('views/maintainer/alice.json', 'alice', () => {}));
    };
    const packages = [{ name: 'kitty' }, { name: 'shader-slang' }];
    const two = said({ count: 2, packages });
    assert.match(text(two), /2 packages failed to build with it: kitty, shader-slang/);
    assert.match(two, /class="merge-warn"/);
    const many = text(said({ count: 1028, onMaster: 5, packages }));
    assert.match(
      many,
      /failed to build with it \(5 on master too\): .*shader-slang and 1,026 more/,
    );
    // Broken anyway: said, not warned of.
    const anyway = said({ count: 1, onMaster: 1, packages: [{ name: 'kitty', onMaster: true }] });
    assert.match(text(anyway), /1 package failed to build with it, on master too: kitty/);
    assert.doesNotMatch(anyway, /class="merge-warn"/);
  });
});

describe('Can be closed', () => {
  test("a maintainer's packages' PRs nixpkgs is past, init ones too", () => {
    store.packages = [
      {
        name: 'macshot',
        supersededPRs: [
          {
            number: 506894,
            title: 'macshot: init at 4.0.4',
            author: 'Myzel394',
            created: '2026-04-05T08:23:13Z',
            now: '4.1.2',
            init: true,
          },
        ],
      },
    ];
    const said = text(closeHtml('views/maintainer/gaetanlepage.json', 'GaetanLepage'));
    assert.match(said, /This init PR can be closed nixpkgs has the package they add now/);
    assert.match(said, /nixpkgs has it now \(4\.1\.2\), added another way/);
    assert.equal(String(closeHtml('views/attention.json', null)), '');
  });

  const closable = (number) => ({
    number,
    title: `pkg${number}: 1 -> 2`,
    author: 'r-ryantm',
    created: '2026-09-01T00:00:00Z',
    now: '3',
  });
  const shown = () => text(closeHtml('views/maintainer/alice.json', 'alice'));

  test('one hidden, that the merge list does not have', () => {
    store.mergeList = [];
    store.packages = [{ name: 'a', supersededPRs: [closable(1), closable(2)] }];
    hiddenPrs.hide(1, prPrint(listedPr(1)));
    pruneHiddenPrs(); // the merge list in: not there, so nothing to say of it
    assert.doesNotMatch(shown(), /#1Hide/);
    assert.match(shown(), /#2Hide/);
    assert.match(shown(), /1 hidden · show them/);
    hiddenPrs.hide(2, prPrint(listedPr(2)));
    assert.match(shown(), /You've hidden the 2 PRs that can be closed here/);
    maintainerView.showHiddenPrs = true;
    assert.match(shown(), /#1Show it again/);
    maintainerView.showHiddenPrs = false;
    hiddenPrs.show(1);
    hiddenPrs.show(2);
  });

  test('one in the merge list too, for a vulnerable package: hidden in both', () => {
    const pr = { ...closable(3), vulnerable: true, who: ['alice'], packages: ['a'] };
    store.mergeList = [pr];
    store.packages = [{ name: 'a', supersededPRs: [closable(3)] }];
    hiddenPrs.hide(3, prPrint(listedPr(3)));
    assert.equal(isPrHidden(pr), true);
    assert.match(shown(), /You've hidden the PR that can be closed here/);
    // The merge list not in yet: no reason to show it meanwhile.
    store.mergeList = null;
    pruneHiddenPrs();
    assert.match(shown(), /You've hidden the PR that can be closed here/);
    // A newer version in its title: back.
    store.mergeList = [{ ...pr, title: 'pkg3: 1 -> 4' }];
    pruneHiddenPrs();
    assert.equal(hiddenPrs.get(3), undefined);
    store.mergeList = [];
  });

  test('one whose title changed: back, and not hidden again by the old title', () => {
    store.mergeList = [];
    const before = [{ name: 'a', supersededPRs: [closable(4)] }];
    store.packages = before;
    hiddenPrs.hide(4, prPrint(listedPr(4)));
    store.packages = [{ name: 'a', supersededPRs: [{ ...closable(4), title: 'pkg4: 1 -> 5' }] }];
    pruneHiddenPrs();
    assert.match(shown(), /#4Hide/);
    store.packages = before;
    assert.match(shown(), /#4Hide/);
  });
});

describe('the page of every maintainer', () => {
  test('a maintainer, linked to their page, with their counts', () => {
    const item = String(maintainerItem(['alice', 12, 3, 0]));
    assert.match(item, /href="\/\?maintainer=alice" data-maintainer="alice">@alice/);
    assert.match(text(item), /@alice12 packages · 3 outdated/);
  });
});
