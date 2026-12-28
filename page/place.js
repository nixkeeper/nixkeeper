// Where a reader is in the list, kept when a row they acted on goes.

// The package to hold in the place of `name` once the list is drawn again:
// itself if it's still shown (the hidden ones are, with "show them"), else
// the next one of those shown before that still is, else the one now after
// the nearest before it (the next page's first, moved up into its place),
// else that one, else the last one shown now (the last page's only row went:
// the page before it is drawn). null when nothing is shown, or `name` wasn't.
// before and after: the names shown, in order.
export function heldName(before, name, after) {
  const at = before.indexOf(name);
  if (at < 0) return null;
  const next = before.slice(at).find((n) => after.includes(n));
  if (next) return next;
  const previous = after.findLastIndex((n) => before.includes(n));
  return (previous >= 0 && after[previous + 1]) || after.at(-1) || null;
}

// How far to scroll for a row now at `top` to be where the other was
// (`was`), but not under what's stuck at the top of the screen (down to
// `stuck`): the other's own top was there when its panel was a long one.
export const scrollToHold = (top, was, stuck) => top - Math.max(was, stuck);
