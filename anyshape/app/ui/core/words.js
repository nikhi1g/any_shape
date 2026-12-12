// What went wrong, in a person's words: what a verb answers a command line with, said for someone
// looking at the window. A command, a flag or a `key=value` never gets through; the console keeps the
// verb's own text.
import { splitArgs } from './dom.js';

const CMD = /\banyshape\b|(^|\s)--\w|\b\w+=\S|\b(shape|place|swap|set|unset|pose|add|remove|group|lib|source|tree|show|check|note|print|export|config|undo) [A-Z]{2,}\b|\b(shape (new|add|edit|list|ops|show|set)|source (find|add))\b/;
/** Text without the sentences and clauses that name a command. */
export function plain(text) {
  const keep = (s) => s && !CMD.test(s);
  return String(text || '').split(/(?<=\.)\s+/).map((s) => (keep(s) ? s : s.split(/;\s+|:\s+(?=\S*\banyshape\b)/).filter(keep).join('; '))).filter(Boolean).join(' ').trim();
}
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
const stop = (t) => (t && !/[.!?]$/.test(t) ? `${t}.` : t);
const bare = (t) => String(t ?? '').replace(/^(['"])(.*)\1$/, '$2');

// [what the verb said, what the window says]; `got` is the thing that was refused
const SAID = [
  [/expected a name not used/, (m, got) => `The name ${got} is taken. Pick another.`],
  [/expected letters, digits, _ and - only/, (m, got) => `${got ? `${got} cannot be a name: use` : 'A name takes'} letters, digits, _ and -, without spaces.`],
  [/expected a part that is not locked/, (m, got) => `${got} is locked. Unlock it first (Cmd L).`],
  [/no locked part is made of; (\S+) is/, (m) => `${m[1]} is locked. Unlock it first (Cmd L).`],
  [/expected a part locked by itself; this one is locked with (\S+?),? /, (m, got) => `${got} is locked together with ${m[1]}. Unlock ${m[1]}.`],
  [/(?:^(\S+) is|this one is) held by a mate \((.+?)\)/, (m, got) => `${m[1] || got} is held by a mate (${m[2]}). To move it by hand, select it and press Free it on the right.`],
  [/nothing else is mated to; (\S+) is held to this one/, (m, got) => `${m[1]} is held to ${got} by a mate. Select ${m[1]} and press Free it first.`],
  [/expected a (child|part) added by hand/, (m, got) => `${got} comes from the design's code, so it cannot be changed this way. Hide it, or pin a note to it saying what should change.`],
  [/a group cannot cut or join/, (m, got) => `${got} was not drawn here, so it cannot join a group.`],
  [/expected a group, got/, (m, got) => `${got} is not a group.`],
  [/this one is swapped to (\S+),/, (m, got) => `${got} is swapped to ${m[1]}. Swap it back before grouping.`],
  [/expected parts in one assembly/, () => 'These parts are in different assemblies. Pick parts of one assembly.'],
  [/expected two or more parts|^group PATH/, () => 'Select two or more parts first.'],
  [/expected a part with (geometry|a body)/, (m, got) => `${got} has no body yet. Add a shape to it first.`],
  [/expected a body to cut|expected a body before/, () => 'There is nothing to change yet. Add a solid first.'],
  [/(?:no node at|expected a path of the design.*, got) '([^']*)'/, (m) => `${m[1] || 'That part'} is not in the design any more.`],
  [/^nothing to (undo|redo)/, (m) => `Nothing to ${m[1]}.`],
  [/expected (?:(\d) )?numbers? > 0/, (m, got, key) => `${cap(key)} must be ${m[1] ? 'numbers' : 'a number'} above 0${got ? `, not ${got}` : ''}.`],
  [/^no config '(.*)'/, (m) => `There is no variant called ${m[1]}.`],
  [/^no note/, () => 'That note is gone.'],
  [/application is not answering|^offline/, () => 'Any Shape has stopped. Close this window and open the project again.'],
  [/changed while this command was running/, () => 'The design changed while this ran. Try again.'],
];

/** `{msg, hint}` of a failed verb as one or two sentences. */
export function person({ msg = '', hint = '' }) {
  const e = /^(?:\w+ )?([\w.]+): expected ([^]*?)(?:, got ([^]*))?$/.exec(msg);
  const got = /\['|\[\d/.test(e?.[3] || '') ? e[3].replace(/[[\]']/g, '') : bare(e?.[3]);
  const key = e ? e[1].toLowerCase().replace(/^path$|^name$|^use$/, 'it') : '';
  for (const [re, say] of SAID) {
    const m = re.exec(msg);
    if (m) return say(m, got, key);
  }
  const more = cap(stop(plain(hint)));
  if (e) {
    const want = plain(e[2].replace(/ like [\d,.-]+$/, ''));
    const what = e[1] === e[1].toUpperCase() || !want ? (got ? `${got} does not fit here` : 'That does not work here') : `${cap(e[1])} cannot be ${got || 'left out'}`;
    return [stop(want ? `${what}: it takes ${want}` : what), want && more.toLowerCase().includes(want.toLowerCase()) ? '' : more].filter(Boolean).join(' ');
  }
  return [cap(stop(plain(msg))) || 'That did not work. The Console tab has the details.', more].filter(Boolean).join(' ');
}

// -- what a step did -------------------------------------------------------------------------------
const list = (ps) => (ps.length > 2 ? `${ps.length} parts` : ps.join(' and '));
const words = (a) => a.filter((x) => !x.includes('=') && !x.startsWith('--'));
const DID = {
  add: (a) => `add ${a[1]}`, remove: (a) => `delete ${list(a)}`, duplicate: (a) => `duplicate ${list(words(a))}`, place: (a) => `${/^(flush|concentric)=/.test(a[1]) ? 'mate' : a[1] === '--clear' ? 'put back' : 'move'} ${a[0]}`,
  drop: (a) => `drop ${list(a)} to the plane`, align: (a) => `align ${list(words(a))}`, group: (a) => `group ${list(words(a))}`, ungroup: (a) => `ungroup ${a[0]}`,
  mirror: (a) => `mirror ${list(words(a))}`, import: (a) => `import ${words(a)[0] || 'a file'}`, lock: (a) => `lock ${list(a)}`, unlock: (a) => `unlock ${list(a)}`, swap: (a) => `swap ${a[0]}`, pose: (a) => `move joint ${list(a.map((x) => x.split('=')[0]))}`,
  set: (a) => `set ${a.map((x) => x.replace(/^\./, '').replace('=', ' to ')).join(', ')}`, unset: (a) => `reset ${a.join(', ')}`, config: (a) => `load variant ${a[1]}`,
  shape([sub, name, what, ...kv]) {
    if (sub === 'add') return `add ${what} to ${name}`;
    if (sub === 'del') return `delete ${what} of ${name}`;
    if (sub === 'scale') return `resize ${name}`;
    if (sub !== 'set') return `${sub === 'new' ? 'add' : 'change'} ${name}`;
    const [k, v] = String(what).split('=');
    return k === 'hole' ? `make ${name} ${v === 'true' ? 'a hole' : 'solid'}` : `${k === 'color' ? 'colour' : k} of ${name}`;
  },
};
/** A saved step as its button said it: `add box2`, not the verbs it was made of. */
export function deed(did) {
  const argv = splitArgs(String(did || ''));
  const lines = argv[0] === 'batch' ? argv.slice(argv.indexOf('--') + 1).map((l) => splitArgs(l)) : [argv];
  const main = lines.find((l) => l[0] === 'add') || lines.find((l) => l[0] !== 'shape') || lines[0] || [];
  const same = lines.filter((l) => l[0] === main[0]);
  if (same.length > 1 && ['remove', 'duplicate', 'place', 'add'].includes(main[0])) {
    return DID[main[0]](main).split(' ')[0] + ` ${list(same.map((l) => (main[0] === 'add' ? l[2] : l[1])))}`;
  }
  return DID[main[0]]?.(main.slice(1)) || words(main).join(' ');
}
