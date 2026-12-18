// Progress text comes from the backend in English; show it in the interface language (PM-08).
import { t } from "./state.svelte.js";

const MAP = [
  [/^Queued — waiting for (\d+) job\(s\) to finish…$/, "pg.queued", m => ({ n: +m[1] })],
  [/^Transcribing segments… (\d+)\/(\d+)$/, "pg.segments", m => ({ i: m[1], n: m[2] })],
  [/^Transcribing (\d+) segments…$/, "pg.segments_n", m => ({ n: m[1] })],
  [/^Loading model on (\w+)…$/, "pg.loading_model", m => ({ device: m[1] })],
  [/^Transcribing your microphone…$/, "pg.mic"],
  [/^Transcribing the other side of the call…$/, "pg.other"],
  [/^Transcribing…$/, "pg.transcribing"],
  [/^Loading audio…$/, "pg.audio"],
  [/^Loading diarization pipeline…$/, "pg.diar_load"],
  [/^Starting diarization…$/, "pg.diar_start"],
  [/^Running speaker diarization…$/, "pg.diar"],
  [/^Moving the data folder…$/, "pg.data_move"],
  [/^Writing the recap…$/, "pg.recap"],
  [/^Updating the recap…$/, "pg.recap_update"],
  [/^Waiting for the speech model download…$/, "pg.wait_asr"],
  [/^Starting…$/, "pg.starting"],
  [/^Done$/, "pg.done"],
];

export function progressText(message) {
  if (!message) return message;
  for (const [re, key, vars] of MAP) {
    const m = message.match(re);
    if (m) return t(key, vars ? vars(m) : undefined);
  }
  return message;                       // titles of items being pushed, etc.
}
