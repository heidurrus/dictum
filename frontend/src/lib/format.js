export function fmtTime(seconds) {
  if (seconds === undefined || seconds === null || seconds === "" || Number.isNaN(Number(seconds))) return "";
  const total = Math.max(0, Math.floor(Number(seconds)));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60;
  const mm = String(m).padStart(2, "0"), ss = String(s).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function fmtDuration(seconds, lang = "ru") {
  if (!seconds) return "";
  const m = Math.round(seconds / 60);
  const unit = lang === "en" ? { min: "min", s: "s" } : { min: "мин", s: "с" };
  return m >= 1 ? `${m} ${unit.min}` : `${Math.round(seconds)} ${unit.s}`;
}

// "18 дек 08:34" (6.1); another year shows it: "02 дек 2025 10:00".
const MONTHS = { ru: ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"],
                 en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] };
export function fmtDate(epochSeconds, lang) {
  if (!epochSeconds) return "";
  const d = new Date(epochSeconds * 1000), pad = n => String(n).padStart(2, "0");
  const year = d.getFullYear() !== new Date().getFullYear() ? ` ${d.getFullYear()}` : "";
  return `${pad(d.getDate())} ${(MONTHS[lang] || MONTHS.ru)[d.getMonth()]}${year} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

// A URL in what people said or wrote, without the punctuation that ends the sentence around it.
const URL_RE = /https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]»'’]/g;

// [{t}, {t, href}]: a line's text with its links, for markup that renders them as <a class="ext">.
export function linkParts(text) {
  const out = [];
  let at = 0;
  for (const m of String(text || "").matchAll(URL_RE)) {
    if (m.index > at) out.push({ t: text.slice(at, m.index) });
    out.push({ t: m[0], href: m[0] });
    at = m.index + m[0].length;
  }
  if (at < String(text || "").length) out.push({ t: text.slice(at) });
  return out;
}

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// Minimal Markdown → HTML for summaries. Escapes first, so model output can never inject HTML.
export function renderMarkdown(md) {
  const inline = t => t
    .replace(URL_RE, u => `<a class="ext" href="${u}" target="_blank" rel="noopener">${u}</a>`)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*\w])\*(?!\s)([^*]+?)\*(?![*\w])/g, "$1<i>$2</i>")        // *italic* (meeting notes)
    // [Name, mm:ss]: the time code is shown, the name goes into the tooltip (6.1).
    .replace(/\[([^[\]]{1,60}?),\s*(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[–-]\s*\d{1,2}:\d{2}(?::\d{2})?)?)\]/g,
             '<span class="ref" title="$1">$2</span>');
  let html = "", list = null;
  const close = () => { if (list) { html += `</${list}>`; list = null; } };
  for (const raw of esc(md).split("\n")) {
    const line = raw.trimEnd();
    let m;
    if ((m = line.match(/^#{1,6}\s+(.*)$/))) { close(); html += `<h3>${inline(m[1])}</h3>`; }
    else if ((m = line.match(/^\s*[-*•]\s+(.*)$/))) {
      if (list !== "ul") { close(); html += "<ul>"; list = "ul"; }
      const box = m[1].match(/^\[([ xX])\]\s+(.*)$/);                             // - [ ] task, - [x] done
      html += box ? `<li class="task${box[1] === " " ? "" : " done"}">${box[1] === " " ? "☐" : "☑"} ${inline(box[2])}</li>`
                  : `<li>${inline(m[1])}</li>`;
    } else if ((m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
      if (list !== "ol") { close(); html += "<ol>"; list = "ol"; }
      html += `<li>${inline(m[1])}</li>`;
    } else if (!line.trim()) close();
    else { close(); html += `<p>${inline(line)}</p>`; }
  }
  close();
  return html;
}

// Text sources: imported as-is, no speech recognition (transcripts, documents, emails).
const TRANSCRIPT_EXTS = [".vtt", ".srt", ".txt", ".docx", ".pdf", ".json", ".md", ".eml", ".msg"];
export const isTranscriptFile = name => TRANSCRIPT_EXTS.some(ext => (name || "").toLowerCase().endsWith(ext));

// Readable default names for machine labels; a name the user gave always wins.
export function speakerDisplay(label, name, t) {
  if (name && name !== label) return name;
  if (label === "BA") return t("spk.ba");
  if (label === "OTHER") return t("spk.other");
  const m = /^SPEAKER_(\d+)$/.exec(label || "");
  if (m) return t("spk.n", { n: Number(m[1]) + 1 });
  return label;
}

export function speakerClass(label, order) {
  const i = order.indexOf(label);
  return `spk-${(i < 0 ? 0 : i) % 5}`;
}
