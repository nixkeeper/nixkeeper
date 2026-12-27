// What this browser keeps for the page (localStorage: nothing is sent
// anywhere): read and written, quietly doing without when storage is
// blocked.
import { attentionPrint } from './status.js';
import { store } from './store.js';

export const stored = (key) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null; // storage blocked: nothing is remembered
  }
};

// Whether it was kept.
export const remember = (key, value) => {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
    return true;
  } catch {
    return false; // storage blocked: it lasts until the page is left
  }
};

// What's hidden here, under key: each thing's id with what it was then (its
// print). Every tab shares it, so each change starts from what's stored now,
// not from what this tab read when it opened: that would undo the hides of
// the tabs beside it.
export function hidesIn(key) {
  let prints = new Map();
  // The prints this tab had when it opened, or set itself.
  const own = new Map();
  let kept = true;

  // Read again what's stored. Without storage, this tab's own stay.
  function reload() {
    if (!kept) return;
    let text;
    try {
      text = localStorage.getItem(key);
    } catch {
      return;
    }
    try {
      prints = new Map(Object.entries(JSON.parse(text || '{}') || {}));
    } catch {
      prints = new Map();
    }
  }
  const save = () => {
    kept = remember(key, prints.size ? JSON.stringify(Object.fromEntries(prints)) : '');
  };

  reload();
  for (const [id, print] of prints) own.set(id, print);
  return {
    reload,
    get: (id) => prints.get(String(id)),
    // Hide id while its print stays this one.
    hide(id, print) {
      reload();
      prints.set(String(id), print);
      own.set(String(id), print);
      save();
    },
    show(id) {
      reload();
      prints.delete(String(id));
      save();
    },
    // Drop the entries among now ([id, print] pairs) whose print changed.
    // Not one another tab hid since this one opened: its data may be newer.
    prune(now) {
      const changed = now.filter(([id, print]) => {
        const was = prints.get(String(id));
        return was !== undefined && was !== print;
      });
      if (!changed.length) return;
      reload();
      let dropped = false;
      for (const [id, print] of changed) {
        const was = prints.get(String(id));
        if (was === undefined || was === print || was !== own.get(String(id))) continue;
        prints.delete(String(id));
        dropped = true;
      }
      if (dropped) save();
    },
  };
}

// "Hide until it changes": in this browser only (localStorage), each hidden
// package by name with what it needed attention for then (attentionPrint).
// Back as soon as that differs; "Show hidden" shows them all, greyed.
export const HIDDEN_KEY = 'nixkeeper-hidden';
export const hiddenPackages = hidesIn(HIDDEN_KEY);

const printNow = (pkg) => attentionPrint(pkg, store.checkedAt);

export const hidePackage = (pkg) => hiddenPackages.hide(pkg.name, printNow(pkg));

// Entries that no longer match dropped, once a view's packages are in.
export const pruneHidden = (list) =>
  hiddenPackages.prune(
    list
      .filter((pkg) => hiddenPackages.get(pkg.name) !== undefined)
      .map((pkg) => [pkg.name, printNow(pkg)]),
  );

// Its print worked out only for one hidden here: the filters ask for every
// package, and working out each print took 55 ms over 13,913.
export const isHidden = (pkg) => {
  const was = hiddenPackages.get(pkg.name);
  return was !== undefined && was === printNow(pkg);
};
