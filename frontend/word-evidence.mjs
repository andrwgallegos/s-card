// Keep the learned token highlighted within the actual words the reader entered.
export function wordEvidence(text, signals) {
  const words = [...text.matchAll(/[\p{L}\p{N}_]+/gu)];
  const list = document.createElement('ul');
  const joined = (a, b) => a[0].length < 36 && b[0].length < 36
    && /^\s+$/.test(text.slice(a.index + a[0].length, b.index));
  const boundary = token => /^(to|and|but|because|then)$/i.test(token);
  for (const {token} of signals.slice(0, 3)) {
    const index = words.findIndex(word => word[0].toLowerCase() === token);
    if (index < 0) continue;
    let left = index, right = index;
    while (left > 0 && index - left < 4 && joined(words[left - 1], words[left]) && !boundary(words[left - 1][0])) left--;
    while (right + 1 < words.length && right - index < 3 && joined(words[right], words[right + 1]) && !boundary(words[right + 1][0])) right++;
    while (right > index && /^(a|an|the|your|my|our|their|of|at|in|for)$/i.test(words[right][0])) right--;
    const word = words[index];
    const item = document.createElement('li');
    const mark = document.createElement('mark');
    mark.textContent = word[0];
    item.append('“' + text.slice(words[left].index, word.index), mark,
      text.slice(word.index + word[0].length, words[right].index + words[right][0].length) + '”');
    list.append(item);
  }
  return list;
}
