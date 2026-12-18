<script>
  // The welcome step's three illustrated panels (prototype-v5 .panel-art): CSS drawings, no bitmaps.
  import { t } from "../lib/state.svelte.js";

  let { kind } = $props();          // "record" | "review" | "whisper"
  const TEXT = { record: ["onb.w.p1", "onb.w.p1_d"], review: ["onb.w.p2", "onb.w.p2_d"], whisper: ["onb.w.p3", "onb.w.p3_d"] };
</script>

<div class="panel-art">
  <div class="art" aria-hidden="true">
    {#if kind === "record"}
      <div class="line" style="left:16px;top:18px;width:60%"></div>
      <div class="line" style="left:16px;top:36px;width:40%"></div>
      <div class="line" style="left:16px;top:54px;width:70%"></div>
      <div class="hud"><b>{t("onb.w.p1_hud")}</b>{t("onb.w.p1_hud_d")}</div>
    {:else if kind === "review"}
      <div class="cardlet" style="left:14px;top:14px;right:40px"><b>{t("onb.w.p2_c1")}</b>{t("onb.w.p2_c1_d")}</div>
      <div class="cardlet" style="left:30px;top:66px;right:14px"><b>{t("onb.w.p2_c2")}</b>{t("onb.w.p2_c2_d")}</div>
      <div class="cardlet" style="left:14px;top:118px;right:60px"><b>{t("onb.w.p2_c3")}</b>{t("onb.w.p2_c3_d")}</div>
    {:else}
      <div class="hud said">{t("onb.w.p3_said")}</div>
      <div class="cardlet" style="left:14px;top:74px;right:40px"><b>{t("onb.w.p3_c1")}</b>{t("onb.w.p3_c1_d")}</div>
      <div class="cardlet" style="left:30px;top:118px;right:14px"><b>{t("onb.w.p3_c2")}</b>{t("onb.w.p3_c2_d")}</div>
    {/if}
  </div>
  <h3>{t(TEXT[kind][0])}</h3>
  <p>{t(TEXT[kind][1])}</p>
</div>

<style>
  .panel-art { background: var(--surface); border: 1px solid var(--field-line); border-radius: var(--r-l); padding: 20px; min-height: 240px; display: grid;
    grid-template-rows: 1fr auto auto; gap: 4px; }
  /* the screen of a little recorder: dot matrix on black */
  .art { border-radius: var(--r-m); position: relative; overflow: hidden; min-height: 160px; margin-bottom: 10px; border: 1px solid var(--field-line);
    background-color: #050506; background-image: radial-gradient(rgba(237,237,234,.07) 1px, transparent 1.5px); background-size: 5px 5px; }
  .line { position: absolute; height: 10px; border-radius: 5px; background: rgba(255,255,255,.12); }
  .hud { position: absolute; left: 14px; right: 14px; bottom: 12px; background: var(--surface-3); border: 1px solid var(--outline); border-radius: var(--r-m);
    padding: 10px; color: var(--text); font-size: 11px; line-height: 15px; }
  .hud.said { top: 12px; bottom: auto; }
  .hud b { display: block; font-size: 12px; margin-bottom: 2px; }
  .cardlet { position: absolute; background: var(--surface-4); color: var(--text); border-radius: var(--r-m); padding: 8px 10px; font-size: 11px; line-height: 14px; }
  .cardlet b { display: block; font-size: 12px; }
  h3 { font-size: 15px; font-weight: 600; color: var(--text); }
  p { color: var(--text-2); font-size: 13px; }
</style>
