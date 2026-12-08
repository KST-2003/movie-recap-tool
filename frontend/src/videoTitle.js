// A short name for a video (owner, 2026-12-08): phones often name a picked file by a document id ("8943878b-334c-4e4e-...") or a camera
// counter ("VID_20261208_164812"); those become "Video 8 Dec 16:48" (ဗီဒီယို in Myanmar). A real name keeps its words, without the
// extension, at most 40 characters. Same rules as backend/main.py nice_title (the server applies them too, also to old uploads).
const ID_LIKE = /^(?:[0-9a-f]{8}(?:-?[0-9a-f]{4}){3}-?[0-9a-f]{12}.*|[0-9a-f_-]{20,}|\d{6,}|(?:vid|img|mov|video|pxl|screen[_ ]?recording|rpreplay[_ -]?final)[_ -]?[\d_ -]{4,}.*|(?:document|msf|primary|raw)[:%].*)$/i;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function videoTitle(name, { lang = 'en', when = new Date() } = {}) {
  let base = String(name || '').split(/[\\/]/).pop().trim();
  base = base.replace(/^recat_\d+_/, '').replace(/\.[A-Za-z0-9]{2,4}$/, '').replace(/^[ ._-]+|[ ._-]+$/g, '');
  const words = base.replace(/_+/g, ' ').trim();
  if (!words || ID_LIKE.test(base) || ID_LIKE.test(words)) {
    const p = (n) => String(n).padStart(2, '0');
    const stamp = `${when.getDate()} ${MONTHS[when.getMonth()]} ${p(when.getHours())}:${p(when.getMinutes())}`;
    return `${lang === 'my' ? 'ဗီဒီယို' : 'Video'} ${stamp}`;
  }
  return words.length <= 40 ? words : `${words.slice(0, 39).trimEnd()}…`;
}
