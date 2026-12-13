"""Self contained HTML renderer for the read only forward dashboard."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_HTML = r"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<title>Aeigis forward journal</title>
<script>
try {
  if (localStorage.getItem("aeigis-theme") === "light") {
    document.documentElement.dataset.theme = "light";
  }
} catch (error) {}
</script>
<style>

:root {
  color-scheme: dark;
  --bg: #0b0e14;
  --bg-elev: #0e1219;
  --surface: #11161e;
  --surface-2: #161c26;
  --surface-3: #1b222d;
  --border: #222a36;
  --border-strong: #333d4c;
  --text: #e7ecf3;
  --muted: #a7b3c2;
  --faint: #8b96a4;
  --accent: #4d9bf5;
  --accent-contrast: #04121f;
  --accent-soft: rgba(77, 155, 245, 0.12);
  --accent-line: rgba(77, 155, 245, 0.45);
  --green: #46c46a;
  --red: #f0616b;
  --amber: #e3b341;
  --radius-lg: 16px;
  --radius: 12px;
  --radius-sm: 9px;
  --shadow: 0 1px 2px rgba(0, 0, 0, 0.35), 0 20px 44px -32px rgba(0, 0, 0, 0.85);
  --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.28);
  --font: "Inter", ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  --maxw: 1240px;
  --gap-section: clamp(28px, 3.4vw, 46px);
  --pad-card: clamp(16px, 1.7vw, 22px);
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 24px;
  --space-6: 32px;
  --fs-label: 0.7rem;
  --fs-xs: 0.74rem;
  --fs-sm: 0.82rem;
  --fs-body: 0.92rem;
  --fs-h3: 0.96rem;
  --fs-h2: 1.14rem;
  --fs-h1: clamp(1.7rem, 3.3vw, 2.5rem);
  --fs-metric: clamp(1.32rem, 1vw + 1.06rem, 1.72rem);
}
html[data-theme="light"] {
  color-scheme: light;
  --bg: #f5f7fa;
  --bg-elev: #ffffff;
  --surface: #ffffff;
  --surface-2: #f1f4f9;
  --surface-3: #e8eef6;
  --border: #e3e9f0;
  --border-strong: #cbd5e1;
  --text: #0f1720;
  --muted: #3f4a57;
  --faint: #46525f;
  --accent: #1f6feb;
  --accent-contrast: #ffffff;
  --accent-soft: rgba(31, 111, 235, 0.10);
  --accent-line: rgba(31, 111, 235, 0.45);
  --green: #17834a;
  --red: #cf3b45;
  --amber: #9a6700;
  --shadow: 0 1px 2px rgba(16, 24, 40, 0.06), 0 20px 46px -34px rgba(16, 24, 40, 0.28);
  --shadow-sm: 0 1px 2px rgba(16, 24, 40, 0.06);
}
*, *::before, *::after { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; scroll-behavior: smooth; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: var(--font);
  font-size: clamp(14px, 0.2vw + 13.5px, 15.5px);
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
  transition: background-color 0.2s ease, color 0.2s ease;
}
body::before {
  content: "";
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background: radial-gradient(880px 440px at 50% -12%, var(--accent-soft), transparent 72%);
  opacity: 0.5;
}
a { color: var(--accent); }
button { font: inherit; }
::selection { background: var(--accent-soft); color: var(--text); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.sprite { position: absolute; width: 0; height: 0; overflow: hidden; }
.icon {
  width: 1.12em;
  height: 1.12em;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  vertical-align: -0.14em;
}
.skip {
  position: absolute;
  left: -9999px;
  top: 8px;
  z-index: 100;
  padding: 8px 12px;
  border-radius: 10px;
  background: var(--accent);
  color: var(--accent-contrast);
  font-weight: 650;
  text-decoration: none;
}
.skip:focus { left: 12px; }

/* Shell */
.wrap {
  width: 100%;
  max-width: var(--maxw);
  margin-inline: auto;
  padding-inline: clamp(14px, 3vw, 36px);
}
.topbar {
  position: sticky;
  top: 0;
  z-index: 30;
  border-bottom: 1px solid var(--border);
  background: color-mix(in srgb, var(--bg) 86%, transparent);
  backdrop-filter: blur(14px);
}
.topbar-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding-block: 12px;
}
.brand { display: flex; align-items: center; gap: 11px; min-width: 0; }
.mark {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 11px;
  background: var(--accent);
  color: var(--accent-contrast);
  box-shadow: 0 8px 22px -14px var(--accent);
}
.mark .icon { width: 20px; height: 20px; stroke-width: 2; }
.brand-text { min-width: 0; }
.brand-text strong { display: block; font-size: 0.92rem; letter-spacing: 0.01em; }
.brand-text span { display: block; color: var(--faint); font-size: 0.68rem; letter-spacing: 0.09em; text-transform: uppercase; }
.top-meta { display: flex; align-items: center; gap: 8px; }

/* Chips */
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 5px 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--muted);
  font-size: var(--fs-xs);
  font-weight: 550;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.chip .icon { color: var(--accent); }
.chip.session { font-family: var(--mono); font-size: 0.68rem; }
.chip.symbols { max-width: 260px; }
.chip.live .icon { color: var(--green); }
.chip.live.stale .icon { color: var(--amber); }
.chip.error {
  border-color: color-mix(in srgb, var(--red) 55%, var(--border));
  color: var(--red);
}
.icon-button {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-2);
  color: var(--muted);
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background-color 0.15s ease;
}
.icon-button:hover { color: var(--text); border-color: var(--border-strong); background: var(--surface-3); }
.icon-button .icon { width: 18px; height: 18px; }
.sun { display: none; }
html[data-theme="light"] .sun { display: block; }
html[data-theme="light"] .moon { display: none; }

/* Layout */
.layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: clamp(16px, 2.4vw, 30px);
  align-items: start;
}
.sidebar {
  position: sticky;
  top: 60px;
  z-index: 26;
  margin-top: var(--space-4);
  min-width: 0;
}
.sidebar nav {
  display: flex;
  gap: 4px;
  overflow-x: auto;
  padding: 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: color-mix(in srgb, var(--bg) 88%, transparent);
  backdrop-filter: blur(14px);
  scrollbar-width: none;
}
.sidebar nav::-webkit-scrollbar { display: none; }
.nav-label { display: none; }
.nav-link {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 11px;
  border-radius: var(--radius-sm);
  color: var(--muted);
  font-size: var(--fs-xs);
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
  transition: color 0.15s ease, background-color 0.15s ease;
}
.nav-link .icon { width: 1rem; height: 1rem; }
.nav-link:hover { color: var(--text); background: var(--surface-2); }
.nav-link.active { color: var(--accent); background: var(--accent-soft); }
.main {
  display: grid;
  gap: var(--gap-section);
  min-width: 0;
  padding-block: clamp(18px, 3vw, 30px) clamp(40px, 6vw, 72px);
}

/* Hero */
.hero {
  display: grid;
  grid-template-columns: 1fr;
  align-items: end;
  gap: clamp(16px, 2.4vw, 30px);
}
.eyebrow {
  margin: 0 0 8px;
  color: var(--accent);
  font-size: var(--fs-label);
  font-weight: 650;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}
h1 {
  margin: 0;
  font-size: var(--fs-h1);
  font-weight: 680;
  letter-spacing: -0.03em;
  line-height: 1.05;
  text-wrap: balance;
}
.lede {
  max-width: 62ch;
  margin: 12px 0 0;
  color: var(--muted);
  font-size: var(--fs-body);
}
.hero-panel { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-start; }

/* Section headers */
section { min-width: 0; scroll-margin-top: 84px; }
.section-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: var(--space-4);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--border);
}
.section-head > .icon { color: var(--accent); width: 1.16rem; height: 1.16rem; }
.section-head h2 { margin: 0; font-size: var(--fs-h2); letter-spacing: -0.01em; font-weight: 650; transition: color 0.15s ease; }
.panel[data-collapsible] > .section-head { cursor: pointer; }
.panel[data-collapsible] > .section-head:hover h2 { color: var(--accent); }
.hint {
  margin-left: auto;
  color: var(--faint);
  font-size: var(--fs-xs);
  font-variant-numeric: tabular-nums;
  text-align: right;
}
.hint.error { color: var(--red); }
.panel { min-width: 0; }

/* Collapse */
.collapse-toggle {
  display: grid;
  place-items: center;
  flex: none;
  width: 30px;
  height: 30px;
  margin-left: auto;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: var(--surface-2);
  color: var(--muted);
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background-color 0.15s ease;
}
.hint + .collapse-toggle { margin-left: 4px; }
.collapse-toggle:hover { color: var(--text); border-color: var(--border-strong); background: var(--surface-3); }
.collapse-toggle .icon { width: 16px; height: 16px; transition: transform 0.2s ease; }
.panel.collapsed > .section-head { margin-bottom: 0; border-bottom: 0; padding-bottom: 0; border-radius: 10px; }
.panel.collapsed > .section-head:hover { opacity: 0.82; }
.panel.collapsed .collapse-toggle .icon { transform: rotate(-90deg); }
.panel.collapsed > .section-head ~ * { display: none !important; }

/* Cards */
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-sm);
}
.stack { display: grid; gap: var(--space-3); }

/* KPI */
.kpi-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}
.kpi {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 106px;
  padding: var(--pad-card);
  border-radius: var(--radius);
}
.kpi-top {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--muted);
  font-size: var(--fs-label);
  font-weight: 650;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}
.kpi-top .icon { color: var(--accent); }
.kpi-value {
  margin-top: auto;
  padding-top: var(--space-3);
  font-size: var(--fs-metric);
  font-weight: 690;
  letter-spacing: -0.025em;
  line-height: 1.08;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.kpi-sub {
  margin-top: 6px;
  overflow: hidden;
  color: var(--faint);
  font-size: var(--fs-xs);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.positive { color: var(--green); }
.negative { color: var(--red); }
.neutral { color: var(--text); }

/* Charts: primary area */
.chart-card { padding: var(--pad-card); }
.chart-panel { padding: var(--pad-card); }
.chart {
  position: relative;
  width: 100%;
  height: clamp(230px, 34vw, 360px);
  min-height: 230px;
}
.chart.small { height: clamp(190px, 24vw, 262px); min-height: 190px; }
.chart svg { display: block; width: 100%; height: 100%; }
.chart-empty {
  display: grid;
  place-items: center;
  gap: 6px;
  height: 100%;
  min-height: 160px;
  padding: 18px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-sm);
  color: var(--faint);
  font-size: var(--fs-sm);
  text-align: center;
}
.chart-empty strong { color: var(--muted); font-weight: 650; }
.chart-empty span { max-width: 44ch; line-height: 1.5; }
.chart-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: var(--space-3);
}
.chart-group { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; min-width: 0; }
.chart-scroll {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  min-width: 0;
  touch-action: pan-x;
  -webkit-overflow-scrolling: touch;
}
.chart-group-label {
  color: var(--faint);
  font-size: var(--fs-label);
  font-weight: 650;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.chart-button {
  min-height: 40px;
  min-width: 40px;
  padding: 8px 13px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--muted);
  font-size: var(--fs-xs);
  font-weight: 620;
  cursor: pointer;
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
  transition: color 0.15s ease, border-color 0.15s ease, background-color 0.15s ease, transform 0.1s ease;
}
.chart-button:hover { color: var(--text); border-color: var(--border-strong); }
.chart-button:active {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--border));
  background: var(--accent-soft);
  color: var(--accent);
  transform: scale(0.97);
}
.chart-button:focus-visible {
  outline: 2px solid color-mix(in srgb, var(--accent) 65%, transparent);
  outline-offset: 2px;
}
.chart-button[aria-pressed="true"] {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--border));
  background: var(--accent-soft);
  color: var(--accent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 22%, transparent);
}
.chart-stage {
  position: relative;
  width: 100%;
  height: clamp(320px, 52vw, 540px);
  min-height: 320px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--bg-elev);
}
.chart-stage .chart-empty { border: 0; height: 100%; }
.chart-stage.is-loading::after {
  content: "Loading candles...";
  position: absolute;
  inset: 0;
  z-index: 4;
  display: grid;
  place-items: center;
  padding: 16px;
  background: color-mix(in srgb, var(--bg-elev) 74%, transparent);
  color: var(--muted);
  font-size: var(--fs-sm);
  font-weight: 600;
  text-align: center;
  pointer-events: none;
}
.chart-overlay {
  position: absolute;
  inset: 0;
  z-index: 2;
  pointer-events: none;
  display: block;
}
.chart-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  margin-top: var(--space-3);
  min-height: 26px;
}
.chart-legend .chip { font-size: 0.71rem; }
.legend-swatch {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 3px;
  background: var(--muted);
}

/* Layers */
.layer-control {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: var(--space-3);
}
.layer-button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 30px;
  padding: 5px 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--muted);
  font-size: 0.72rem;
  font-weight: 620;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background-color 0.15s ease, opacity 0.15s ease;
}
.layer-button .icon { width: 0.95rem; height: 0.95rem; }
.layer-button:hover { color: var(--text); border-color: var(--border-strong); }
.layer-button[aria-pressed="true"] {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--border));
  background: var(--accent-soft);
  color: var(--accent);
}
.layer-button[aria-pressed="false"] { opacity: 0.62; }

/* Breakdown */
.breakdown-grid { display: grid; gap: clamp(14px, 2vw, 20px); }
.dimension { padding: clamp(14px, 2vw, 20px); }
.dimension-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
.dimension-head h3 { margin: 0; font-size: var(--fs-h3); letter-spacing: 0.01em; }
.dimension-head span { color: var(--faint); font-size: var(--fs-xs); }
.chart-pair { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
.chart-block { min-width: 0; }
.chart-block h4 {
  margin: 0 0 8px;
  color: var(--muted);
  font-size: var(--fs-label);
  font-weight: 650;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

/* Tables */
.table-wrap { padding: clamp(6px, 1vw, 10px); overflow-x: auto; }
table { width: 100%; min-width: 840px; border-collapse: collapse; font-size: var(--fs-sm); }
caption { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
thead th {
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  color: var(--muted);
  font-size: var(--fs-label);
  font-weight: 650;
  letter-spacing: 0.07em;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}
tbody td { padding: 12px; border-bottom: 1px solid var(--border); vertical-align: middle; }
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: var(--surface-2); }
.numeric { text-align: right; font-variant-numeric: tabular-nums; }
th.numeric { text-align: right; }
.sym { font-weight: 650; }
.mono { font-family: var(--mono); font-size: 0.78rem; }

/* Badges */
.badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--muted);
  font-size: 0.71rem;
  font-weight: 650;
  white-space: nowrap;
}
.badge.win, .badge.long, .badge.ok {
  border-color: color-mix(in srgb, var(--green) 35%, var(--border));
  background: color-mix(in srgb, var(--green) 12%, transparent);
  color: var(--green);
}
.badge.loss, .badge.short, .badge.bad {
  border-color: color-mix(in srgb, var(--red) 35%, var(--border));
  background: color-mix(in srgb, var(--red) 12%, transparent);
  color: var(--red);
}
.badge.open, .badge.note {
  border-color: color-mix(in srgb, var(--accent) 35%, var(--border));
  background: var(--accent-soft);
  color: var(--accent);
}
.badge.flat { color: var(--muted); }

/* Evidence + TCR stacks */
.evidence-tables { display: grid; gap: clamp(14px, 2vw, 20px); margin-top: clamp(14px, 2vw, 18px); }
.tcr-stack { display: grid; gap: clamp(14px, 2vw, 18px); margin-top: clamp(14px, 2vw, 18px); }
.tcr-stack .chart { height: clamp(190px, 24vw, 250px); min-height: 190px; }

/* Items + empty */
.item { padding: clamp(14px, 2vw, 18px); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow-sm); }
.item-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.item-title { font-weight: 650; }
.item-time { margin-left: auto; color: var(--faint); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
.item-body { margin: 10px 0 0; color: var(--muted); font-size: var(--fs-sm); line-height: 1.6; overflow-wrap: anywhere; }
.item-meta { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.item-meta .chip { padding: 4px 8px; font-size: 0.71rem; }
.empty {
  display: grid;
  justify-items: center;
  gap: 8px;
  padding: clamp(20px, 3vw, 30px);
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--faint);
  font-size: var(--fs-sm);
  text-align: center;
}
.empty .icon { width: 1.3rem; height: 1.3rem; color: var(--faint); }
.empty span { max-width: 52ch; line-height: 1.55; }

/* Quality */
.badge-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-3); }
.quality { padding: var(--pad-card); border-radius: var(--radius); }
.quality-top { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: var(--fs-label); font-weight: 650; letter-spacing: 0.05em; text-transform: uppercase; }
.quality-top .icon { color: var(--accent); }
.quality-value { margin-top: 10px; font-size: clamp(1.2rem, 0.8vw + 0.98rem, 1.5rem); font-weight: 680; letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }
.quality-note { margin-top: 5px; color: var(--faint); font-size: var(--fs-xs); }
.quality-detail { margin-top: var(--space-4); }
.quality-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px 16px;
  padding: 9px 0;
  border-top: 1px solid var(--border);
  color: var(--muted);
  font-size: var(--fs-sm);
}
.quality-row span:last-child { color: var(--faint); font-variant-numeric: tabular-nums; }
.quality-note-long { margin: 12px 0 0; color: var(--faint); font-size: var(--fs-xs); line-height: 1.6; overflow-wrap: anywhere; }

/* News / calendar / major events */
.news-banner { padding: clamp(16px, 2.4vw, 22px); }
.news-banner-top { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px 14px; }
.news-banner-top .eyebrow { margin: 0; }
.news-banner-next { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 12px; margin-top: 10px; }
.news-banner-next strong { font-size: clamp(1.02rem, 1vw + 0.82rem, 1.26rem); }
.banner-label { color: var(--faint); font-size: var(--fs-label); font-weight: 650; letter-spacing: 0.08em; text-transform: uppercase; }
.countdown {
  font-family: var(--mono);
  font-size: var(--fs-xs);
  font-variant-numeric: tabular-nums;
  color: var(--accent);
  border: 1px solid color-mix(in srgb, var(--accent) 35%, var(--border));
  background: var(--accent-soft);
  border-radius: 999px;
  padding: 3px 9px;
}
.major-strip { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 14px; }
.major-chip { display: inline-flex; align-items: center; gap: 6px; padding: 5px 9px; border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--surface-2); color: var(--muted); font-size: var(--fs-xs); }
.major-chip time { color: var(--faint); font-variant-numeric: tabular-nums; }
.news-item.major { border-color: color-mix(in srgb, var(--amber) 38%, var(--border)); }
.news-head { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.news-title { font-weight: 650; }
.news-time { margin-left: auto; color: var(--faint); font-size: 0.72rem; font-variant-numeric: tabular-nums; }
.news-values { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 9px; }
.news-explain { display: grid; gap: 7px; margin-top: 12px; }
.explain-row { display: grid; gap: 2px; color: var(--muted); font-size: var(--fs-sm); line-height: 1.55; }
.explain-label { color: var(--faint); font-size: 0.65rem; font-weight: 650; letter-spacing: 0.07em; text-transform: uppercase; }
.badge.impact-high { border-color: color-mix(in srgb, var(--amber) 45%, var(--border)); background: color-mix(in srgb, var(--amber) 13%, transparent); color: var(--amber); }
.badge.impact-medium { border-color: color-mix(in srgb, var(--accent) 30%, var(--border)); background: var(--accent-soft); color: var(--accent); }
.badge.impact-low, .badge.impact-holiday { color: var(--faint); }
.badge.major { border-color: color-mix(in srgb, var(--amber) 40%, var(--border)); background: color-mix(in srgb, var(--amber) 12%, transparent); color: var(--amber); }

/* Heatmap */
.heatmap-meta { display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 14px; }
.breadth-read { margin: 0 0 14px; color: var(--muted); font-size: var(--fs-sm); line-height: 1.6; }
.heatmap-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.coin {
  min-width: 0;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  overflow: hidden;
}
.coin-top { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; }
.coin-symbol { font-weight: 700; font-size: var(--fs-sm); letter-spacing: 0.01em; }
.coin-change { font-size: 0.75rem; font-weight: 650; font-variant-numeric: tabular-nums; }
.coin-name { margin-top: 2px; overflow: hidden; color: var(--faint); font-size: 0.67rem; text-overflow: ellipsis; white-space: nowrap; }
.coin-price { margin-top: 5px; color: var(--muted); font-family: var(--mono); font-size: 0.72rem; font-variant-numeric: tabular-nums; }
.coin.up .coin-change { color: var(--green); }
.coin.down .coin-change { color: var(--red); }
.coin.flat .coin-change { color: var(--muted); }

/* Footer */
.footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px 18px;
  padding-top: 18px;
  border-top: 1px solid var(--border);
  color: var(--faint);
  font-size: var(--fs-xs);
}
.noscript { margin: 20px 0; padding: 16px; border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface); color: var(--muted); }

/* Declutter: bound the very long detail lists so they scroll inside their panel */
.table-wrap { scrollbar-width: thin; }
#evidenceDecisions .table-wrap,
#tcrTrades .table-wrap,
#tcrSymbols .table-wrap {
  max-height: min(70vh, 560px);
  overflow: auto;
}
#evidenceDecisions thead th,
#tcrTrades thead th,
#tcrSymbols thead th { position: sticky; top: 0; background: var(--surface); z-index: 2; }
#calendarList {
  max-height: min(72vh, 620px);
  overflow-y: auto;
  padding-right: 6px;
}
#calendarList::-webkit-scrollbar,
.table-wrap::-webkit-scrollbar { width: 10px; height: 10px; }
#calendarList::-webkit-scrollbar-thumb,
.table-wrap::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 8px; border: 2px solid transparent; background-clip: content-box; }

/* Responsive */
@media (min-width: 560px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .badge-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .heatmap-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (min-width: 860px) {
  .kpi-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .chart-pair { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: clamp(16px, 2vw, 24px); }
  .heatmap-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .hero { grid-template-columns: minmax(0, 1.5fr) minmax(280px, 0.8fr); }
  .hero-panel { justify-content: flex-end; }
}
@media (min-width: 1000px) {
  .layout { grid-template-columns: 216px minmax(0, 1fr); gap: clamp(24px, 3vw, 40px); }
  .sidebar { top: 76px; margin-top: clamp(30px, 4vw, 50px); }
  .sidebar nav {
    flex-direction: column;
    overflow: visible;
    gap: 2px;
    padding: 10px;
    background: var(--surface);
  }
  .nav-link { width: 100%; }
  .nav-label {
    display: block;
    padding: 12px 11px 4px;
    color: var(--faint);
    font-size: 0.62rem;
    font-weight: 700;
    letter-spacing: 0.11em;
    text-transform: uppercase;
  }
  .nav-label:first-child { padding-top: 2px; }
}
@media (min-width: 1200px) {
  .badge-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .heatmap-grid { grid-template-columns: repeat(5, minmax(0, 1fr)); }
}
@media (max-width: 760px) {
  .chart-toolbar { flex-direction: column; align-items: stretch; gap: 12px; }
  .chart-group { width: 100%; display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; }
  .chart-scroll {
    flex-wrap: nowrap;
    overflow-x: auto;
    touch-action: pan-x;
    padding: 2px 2px 8px;
    scrollbar-width: thin;
    -webkit-overflow-scrolling: touch;
  }
  .chart-scroll .chart-button { flex: 0 0 auto; }
  .chart-button { min-height: 40px; padding: 8px 14px; font-size: 0.8rem; }
  .table-wrap { padding: 0; overflow: visible; border: 0; background: none; box-shadow: none; }
  table { display: block; min-width: 0; }
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  tbody { display: grid; gap: 12px; }
  tbody tr { display: block; padding: 14px 16px; border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface); box-shadow: var(--shadow-sm); }
  tbody td { display: flex; align-items: baseline; justify-content: space-between; gap: 18px; padding: 5px 0; border: 0; text-align: right; }
  tbody td::before {
    content: attr(data-label);
    flex: none;
    color: var(--faint);
    font-size: 0.7rem;
    font-weight: 650;
    letter-spacing: 0.06em;
    text-align: left;
    text-transform: uppercase;
  }
  tbody td[data-label="Symbol"] { padding-bottom: 9px; font-size: 1rem; justify-content: flex-start; text-align: left; }
  tbody td[data-label="Symbol"]::before { display: none; }
  tbody td:last-child { padding-bottom: 0; }
  tbody tr:hover { background: var(--surface); }
}
@media (max-width: 420px) {
  .wrap { padding-inline: 12px; }
  .topbar-inner { gap: 8px; }
  .brand-text span { display: none; }
  .top-meta { gap: 6px; }
  .chip { padding: 5px 8px; font-size: 0.7rem; }
  .chip.symbols { max-width: 132px; }
  h1 { font-size: clamp(1.55rem, 8vw, 1.95rem); }
  .lede { font-size: 0.9rem; }
  .section-head { flex-wrap: wrap; }
  .section-head .hint { order: 3; width: 100%; margin-left: 0; text-align: left; font-size: 0.72rem; }
  .chart-card, .chart-panel { padding: 12px; }
  .chart-stage { height: clamp(280px, 74vw, 340px); min-height: 280px; }
  .layer-control { gap: 5px; }
  .layer-button { min-height: 34px; padding: 5px 8px; font-size: 0.7rem; }
  .chart-button { min-height: 42px; padding: 8px 12px; font-size: 0.78rem; }
  .chart-legend { gap: 5px; margin-top: 10px; }
  .chart-legend .chip { padding: 4px 7px; font-size: 0.68rem; }
  .empty { padding: 18px 14px; }
  .item { padding: 13px; }
}
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  *, *::before, *::after { transition: none !important; animation: none !important; }
}
</style>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<svg class="sprite" aria-hidden="true">
  <defs>
    <symbol id="i-mark" viewBox="0 0 24 24"><path d="M4 19 12 4l8 15"/><path d="M7.5 13h9"/></symbol>
    <symbol id="i-activity" viewBox="0 0 24 24"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></symbol>
    <symbol id="i-trend" viewBox="0 0 24 24"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></symbol>
    <symbol id="i-list" viewBox="0 0 24 24"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/></symbol>
    <symbol id="i-bars" viewBox="0 0 24 24"><line x1="12" y1="20" x2="12" y2="10"/><line x1="18" y1="20" x2="18" y2="4"/><line x1="6" y1="20" x2="6" y2="16"/></symbol>
    <symbol id="i-x" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></symbol>
    <symbol id="i-search" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><line x1="16" y1="16" x2="21" y2="21"/></symbol>
    <symbol id="i-db" viewBox="0 0 24 24"><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/></symbol>
    <symbol id="i-wallet" viewBox="0 0 24 24"><path d="M20 7H5a2 2 0 0 1 0-4h13v4"/><path d="M3 5v14a2 2 0 0 0 2 2h15V7"/><path d="M16 13h.01"/></symbol>
    <symbol id="i-target" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/></symbol>
    <symbol id="i-down" viewBox="0 0 24 24"><polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/></symbol>
    <symbol id="i-scale" viewBox="0 0 24 24"><path d="M12 3v18"/><path d="M5 7h14"/><path d="M5 7 2 14h6L5 7z"/><path d="M19 7l-3 7h6l-3-7z"/></symbol>
    <symbol id="i-r" viewBox="0 0 24 24"><path d="M6 20V5h7a4 4 0 0 1 0 8H6"/><path d="m13 13 5 7"/></symbol>
    <symbol id="i-alert" viewBox="0 0 24 24"><path d="M10.3 4.3 2.5 18a2 2 0 0 0 1.7 3h15.6a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></symbol>
    <symbol id="i-check" viewBox="0 0 24 24"><path d="m20 6-11 11-5-5"/></symbol>
    <symbol id="i-clock" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15.5 14"/></symbol>
    <symbol id="i-layers" viewBox="0 0 24 24"><path d="m12 3 9 5-9 5-9-5 9-5z"/><path d="m3 13 9 5 9-5"/></symbol>
    <symbol id="i-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></symbol>
    <symbol id="i-moon" viewBox="0 0 24 24"><path d="M20 14.5A8 8 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></symbol>
    <symbol id="i-calendar" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="16" rx="2"/><line x1="16" y1="3" x2="16" y2="7"/><line x1="8" y1="3" x2="8" y2="7"/><line x1="3" y1="11" x2="21" y2="11"/></symbol>
    <symbol id="i-coins" viewBox="0 0 24 24"><circle cx="9" cy="9" r="5"/><path d="M15.5 5.3a5 5 0 0 1 0 9.4"/><path d="M6 15.5a6 6 0 0 0 11 3"/></symbol>
    <symbol id="i-candles" viewBox="0 0 24 24"><path d="M6 4v16M6 8h3v8H6z"/><path d="M15 3v18M15 6h3v9h-3z"/></symbol>
    <symbol id="i-chevron" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"/></symbol>
    <symbol id="i-eye" viewBox="0 0 24 24"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></symbol>
    <symbol id="i-eye-off" viewBox="0 0 24 24"><path d="M3 3l18 18"/><path d="M10.6 5.2A10.9 10.9 0 0 1 12 5c6.5 0 10 7 10 7a18 18 0 0 1-3.2 4.1"/><path d="M6.6 6.6A18 18 0 0 0 2 12s3.5 7 10 7a10.8 10.8 0 0 0 5.4-1.4"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></symbol>
    <symbol id="i-live" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8"/></symbol>
  </defs>
</svg>
<header class="topbar">
  <div class="wrap topbar-inner">
    <div class="brand">
      <span class="mark"><svg class="icon" aria-hidden="true"><use href="#i-mark"></use></svg></span>
      <span class="brand-text"><strong>Aeigis</strong><span>Forward journal</span></span>
    </div>
    <div class="top-meta">
      <span class="chip" id="modeChip"></span>
      <span class="chip live" id="liveChip" title="Live data status"><svg class="icon" aria-hidden="true"><use href="#i-live"></use></svg><span id="liveChipText">Connecting</span></span>
      <button class="icon-button" id="themeToggle" type="button" aria-label="Switch to light theme">
        <svg class="icon moon" aria-hidden="true"><use href="#i-moon"></use></svg>
        <svg class="icon sun" aria-hidden="true"><use href="#i-sun"></use></svg>
      </button>
    </div>
  </div>
</header>
<div class="wrap layout">
<aside class="sidebar" aria-label="Section navigation">
  <nav>
    <span class="nav-label">Live</span>
    <a class="nav-link" href="#charts"><svg class="icon" aria-hidden="true"><use href="#i-candles"></use></svg>Charts</a>
    <a class="nav-link" href="#major-events"><svg class="icon" aria-hidden="true"><use href="#i-calendar"></use></svg>Major events</a>
    <span class="nav-label">Performance</span>
    <a class="nav-link" href="#performance"><svg class="icon" aria-hidden="true"><use href="#i-activity"></use></svg>Performance</a>
    <span class="nav-label">Evidence</span>
    <a class="nav-link" href="#evidence"><svg class="icon" aria-hidden="true"><use href="#i-db"></use></svg>Evidence</a>
    <a class="nav-link" href="#tcr-backtest"><svg class="icon" aria-hidden="true"><use href="#i-target"></use></svg>TCR backtest</a>
    <span class="nav-label">Context</span>
    <a class="nav-link" href="#calendar"><svg class="icon" aria-hidden="true"><use href="#i-list"></use></svg>Calendar</a>
    <a class="nav-link" href="#heatmap"><svg class="icon" aria-hidden="true"><use href="#i-coins"></use></svg>Heatmap</a>
    <span class="nav-label">Journal</span>
    <a class="nav-link" href="#equity"><svg class="icon" aria-hidden="true"><use href="#i-trend"></use></svg>Equity</a>
    <a class="nav-link" href="#trades"><svg class="icon" aria-hidden="true"><use href="#i-list"></use></svg>Trades</a>
    <a class="nav-link" href="#breakdowns"><svg class="icon" aria-hidden="true"><use href="#i-bars"></use></svg>Breakdowns</a>
    <span class="nav-label">Audit</span>
    <a class="nav-link" href="#rejected"><svg class="icon" aria-hidden="true"><use href="#i-x"></use></svg>Rejected</a>
    <a class="nav-link" href="#missed"><svg class="icon" aria-hidden="true"><use href="#i-search"></use></svg>Missed</a>
    <a class="nav-link" href="#quality"><svg class="icon" aria-hidden="true"><use href="#i-db"></use></svg>Data quality</a>
  </nav>
</aside>
<main id="main" class="main">
  <section class="hero" aria-labelledby="pageTitle">
    <div>
      <p class="eyebrow">Read only paper record</p>
      <h1 id="pageTitle">Forward test dashboard</h1>
      <p class="lede" id="lede"></p>
    </div>
    <div class="hero-panel" id="heroPanel"></div>
  </section>

  <section class="panel" id="charts" data-collapsible aria-labelledby="chartsTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-candles"></use></svg>
      <h2 id="chartsTitle">Charts</h2>
      <span class="hint" id="chartsHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Charts"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <article class="card chart-card chart-panel">
      <div class="chart-toolbar">
        <div class="chart-group" id="chartSymbols" role="group" aria-label="Chart symbol"></div>
        <div class="chart-group" id="chartTimeframes" role="group" aria-label="Chart timeframe"></div>
      </div>
      <div class="layer-control" id="chartLayers" role="group" aria-label="Chart layers">
        <span class="chart-group-label">Layers</span>
        <button type="button" class="layer-button" data-layer="order_blocks" aria-pressed="true" title="Hide Order Blocks"><svg class="icon" aria-hidden="true"><use href="#i-eye"></use></svg>Order Blocks</button>
        <button type="button" class="layer-button" data-layer="structure" aria-pressed="true" title="Hide BOS/CHoCH"><svg class="icon" aria-hidden="true"><use href="#i-eye"></use></svg>BOS/CHoCH</button>
        <button type="button" class="layer-button" data-layer="fvg" aria-pressed="false" title="Show FVG"><svg class="icon" aria-hidden="true"><use href="#i-eye-off"></use></svg>FVG</button>
        <button type="button" class="layer-button" data-layer="swings" aria-pressed="false" title="Show Swing points"><svg class="icon" aria-hidden="true"><use href="#i-eye-off"></use></svg>Swing points</button>
        <button type="button" class="layer-button" data-layer="trade" aria-pressed="true" title="Hide Trade levels"><svg class="icon" aria-hidden="true"><use href="#i-eye"></use></svg>Trade levels</button>
        <button type="button" class="layer-button" data-layer="equilibrium" aria-pressed="true" title="Hide Equilibrium"><svg class="icon" aria-hidden="true"><use href="#i-eye"></use></svg>Equilibrium</button>
      </div>
      <div class="chart-stage" id="chartStage" role="img" aria-label="SMC candlestick chart">
        <div class="chart-empty"><strong>No cached candles yet</strong><span>Generate the dashboard with chart data to draw the SMC chart.</span></div>
      </div>
      <div class="chart-legend" id="chartLegend"></div>
    </article>
  </section>

  <section class="panel" id="major-events" data-collapsible aria-labelledby="majorEventsTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-calendar"></use></svg>
      <h2 id="majorEventsTitle">Major events this week</h2>
      <span class="hint" id="majorEventsHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Major events"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div id="majorEventsBanner"></div>
  </section>

  <section class="panel" id="performance" data-collapsible aria-labelledby="performanceTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-activity"></use></svg>
      <h2 id="performanceTitle">Performance</h2>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Performance"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="kpi-grid" id="kpiGrid"></div>
  </section>

  <section class="panel" id="evidence" data-collapsible aria-labelledby="evidenceTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-db"></use></svg>
      <h2 id="evidenceTitle">Evidence</h2>
      <span class="hint" id="evidenceHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Evidence"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="kpi-grid" id="evidenceKpis"></div>
    <div class="evidence-tables">
      <div id="evidenceDecisions"></div>
      <div id="evidenceOpen"></div>
      <div id="evidenceSymbols"></div>
    </div>
  </section>

  <section class="panel" id="tcr-backtest" data-collapsible aria-labelledby="tcrBacktestTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-target"></use></svg>
      <h2 id="tcrBacktestTitle">TCR backtest</h2>
      <span class="hint" id="tcrBacktestHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse TCR backtest"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="kpi-grid" id="tcrKpis"></div>
    <div class="tcr-stack">
      <div id="tcrSymbols"></div>
      <article class="card chart-card">
        <div class="chart small" id="tcrEquityChart" role="img" aria-label="TCR equity curve from trade sequence"></div>
      </article>
      <div id="tcrTrades"></div>
    </div>
  </section>

  <section class="panel" id="calendar" data-collapsible data-collapsed-default="true" aria-labelledby="calendarTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-list"></use></svg>
      <h2 id="calendarTitle">Economic calendar</h2>
      <span class="hint" id="calendarHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Economic calendar"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="stack" id="calendarList"></div>
  </section>

  <section class="panel" id="heatmap" data-collapsible data-collapsed-default="true" aria-labelledby="heatmapTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-coins"></use></svg>
      <h2 id="heatmapTitle">Crypto heatmap</h2>
      <span class="hint" id="heatmapHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Crypto heatmap"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="card chart-card" id="heatmapPanel"></div>
  </section>

  <section class="panel" id="equity" data-collapsible aria-labelledby="equityTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-trend"></use></svg>
      <h2 id="equityTitle">Equity curve</h2>
      <span class="hint" id="equityRange"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Equity curve"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <article class="card chart-card">
      <div class="chart" id="equityChart" role="img" aria-label="Equity curve"></div>
    </article>
  </section>

  <section class="panel" id="trades" data-collapsible aria-labelledby="tradesTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-list"></use></svg>
      <h2 id="tradesTitle">Trades</h2>
      <span class="hint" id="tradesHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Trades"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div id="tradesArea"></div>
  </section>

  <section class="panel" id="breakdowns" data-collapsible data-collapsed-default="true" aria-labelledby="breakdownTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-bars"></use></svg>
      <h2 id="breakdownTitle">Breakdowns</h2>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Breakdowns"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="breakdown-grid" id="breakdownGrid"></div>
  </section>

  <section class="panel" id="rejected" data-collapsible data-collapsed-default="true" aria-labelledby="rejectedTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-x"></use></svg>
      <h2 id="rejectedTitle">Rejected setups</h2>
      <span class="hint" id="rejectedHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Rejected setups"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="stack" id="rejectedList"></div>
  </section>

  <section class="panel" id="missed" data-collapsible data-collapsed-default="true" aria-labelledby="missedTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-search"></use></svg>
      <h2 id="missedTitle">Missed opportunities</h2>
      <span class="hint" id="missedHint"></span>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Missed opportunities"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="stack" id="missedList"></div>
  </section>

  <section class="panel" id="quality" data-collapsible data-collapsed-default="true" aria-labelledby="qualityTitle">
    <div class="section-head">
      <svg class="icon" aria-hidden="true"><use href="#i-db"></use></svg>
      <h2 id="qualityTitle">Data quality</h2>
      <button class="collapse-toggle" type="button" aria-expanded="true" aria-label="Collapse Data quality"><svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg></button>
    </div>
    <div class="badge-grid" id="qualityGrid"></div>
    <div class="quality-detail" id="qualityDetail"></div>
  </section>

  <footer class="footer">
    <span id="footerSource">Source</span>
    <span id="footerGenerated"></span>
  </footer>
</main>
</div>
<noscript><div class="wrap noscript">This dashboard needs JavaScript to show the journal data and charts.</div></noscript>
<script id="dashboard-data" type="application/json">__DATA_JSON__</script>
<script id="lightweight-charts-vendored">__LWC_JS__</script>
<script id="chartjs-vendored">__CHARTJS_JS__</script>
<script>
(function () {
  "use strict";
  var DATA = JSON.parse(document.getElementById("dashboard-data").textContent);
  var root = document.documentElement;
  var charts = [];
  var moneyFormatter = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  var numberFormatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
  var priceFormatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 });
  var countdownTimer = null;
  var liveTimer = null;
  var layerDefaults = {
    order_blocks: true,
    structure: true,
    fvg: false,
    swings: false,
    trade: true,
    equilibrium: true
  };
  var layerLabels = [
    ["order_blocks", "Order Blocks"],
    ["structure", "BOS/CHoCH"],
    ["fvg", "FVG"],
    ["swings", "Swing points"],
    ["trade", "Trade levels"],
    ["equilibrium", "Equilibrium"]
  ];
  var strategyTimeframes = (DATA.charts && DATA.charts.strategyTimeframes) || ["H4", "M15", "M5"];
  var layerStored = readStored("aeigis-chart-layers", {}) || {};
  var layerState = loadLayerState((DATA.charts && DATA.charts.default && DATA.charts.default.timeframe) || "M15");

  function byId(id) { return document.getElementById(id); }
  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
    });
  }
  function css(name) {
    return getComputedStyle(root).getPropertyValue(name).trim();
  }
  function money(value) {
    return value == null || isNaN(value) ? "n/a" : moneyFormatter.format(value);
  }
  function signedMoney(value) {
    if (value == null || isNaN(value)) return "n/a";
    var sign = value > 0 ? "+" : "";
    return sign + moneyFormatter.format(value);
  }
  function percentFromRatio(value) {
    return value == null || isNaN(value) ? "n/a" : (value * 100).toFixed(1) + "%";
  }
  function percentValue(value) {
    return value == null || isNaN(value) ? "n/a" : Number(value).toFixed(2) + "%";
  }
  function number(value, digits) {
    if (value == null || isNaN(value)) return "n/a";
    return Number(value).toFixed(digits == null ? 2 : digits);
  }
  function rValue(value) {
    return value == null || isNaN(value) ? "n/a" : Number(value).toFixed(2) + " R";
  }
  function tone(value) {
    if (value == null || isNaN(value) || value === 0) return "neutral";
    return value > 0 ? "positive" : "negative";
  }
  function shortTime(value) {
    if (!value) return "n/a";
    var date = new Date(value);
    if (isNaN(date.getTime())) return String(value);
    return date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  function fullTime(value) {
    if (!value) return "n/a";
    var date = new Date(value);
    if (isNaN(date.getTime())) return String(value);
    return date.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  function truncate(value, size) {
    var text = String(value == null ? "" : value);
    return text.length > size ? text.slice(0, size - 3) + "..." : text;
  }
  function plural(count, one, many) {
    return Number(count) + " " + (Number(count) === 1 ? one : (many || one + "s"));
  }
  function displaySymbol(value) {
    var text = String(value == null ? "" : value).trim();
    if (!text) return "n/a";
    if (text.indexOf("/") >= 0) return text.toUpperCase();
    var upper = text.toUpperCase();
    if (upper.indexOf(":") >= 0) upper = upper.split(":").pop();
    upper = upper.replace(/^FRX/, "").replace(/^CRY/, "");
    var bases = ["US30", "US500", "NAS100", "SPX500", "GER30", "UK100", "JP225", "AUS200", "HK50", "EU50", "FRA40", "BTC", "ETH", "BCH", "LTC", "XRP", "DOT", "ADA", "SOL", "DOGE", "BNB", "XAU", "XAG", "XPT", "XPD"];
    for (var i = 0; i < bases.length; i += 1) {
      var base = bases[i];
      if (upper.indexOf(base) === 0 && upper.length > base.length) {
        return base + "/" + upper.slice(base.length);
      }
    }
    if (upper.length === 6) return upper.slice(0, 3) + "/" + upper.slice(3);
    return text;
  }
  function barRange(bars) {
    if (!bars || !bars.length) return "";
    return shortTime(new Date(bars[0].time * 1000).toISOString()) + " to " +
      shortTime(new Date(bars[bars.length - 1].time * 1000).toISOString());
  }
  function chartEmptyHtml(title, detail) {
    return '<div class="chart-empty"><strong>' + esc(title) + "</strong><span>" + esc(detail) + "</span></div>";
  }
  function sideClass(side) {
    var value = String(side || "").toUpperCase();
    if (value === "LONG" || value === "BUY") return "long";
    if (value === "SHORT" || value === "SELL") return "short";
    return "";
  }
  function outcomeClass(outcome) {
    return { WIN: "win", LOSS: "loss", OPEN: "open", FLAT: "flat" }[String(outcome || "").toUpperCase()] || "";
  }
  function emptyState(text) {
    return '<div class="empty"><svg class="icon" aria-hidden="true"><use href="#i-search"></use></svg><span>' + esc(text) + "</span></div>";
  }
  function signedPercent(value, digits) {
    if (value == null || isNaN(value)) return "n/a";
    var text = Number(value).toFixed(digits == null ? 2 : digits) + "%";
    return value > 0 ? "+" + text : text;
  }
  function impactClass(impact) {
    var value = String(impact || "").toLowerCase();
    if (value === "high") return "impact-high";
    if (value === "medium") return "impact-medium";
    if (value === "holiday") return "impact-holiday";
    return "impact-low";
  }
  function compactMoney(value) {
    if (value == null || isNaN(value)) return "n/a";
    var abs = Math.abs(value);
    if (abs >= 1e12) return "$" + (value / 1e12).toFixed(2) + "T";
    if (abs >= 1e9) return "$" + (value / 1e9).toFixed(2) + "B";
    if (abs >= 1e6) return "$" + (value / 1e6).toFixed(2) + "M";
    return "$" + moneyFormatter.format(value);
  }
  function countdownText(target) {
    var time = new Date(target).getTime();
    if (isNaN(time)) return "n/a";
    var diff = time - Date.now();
    if (diff <= 0) return "live or passed";
    var seconds = Math.floor(diff / 1000);
    var days = Math.floor(seconds / 86400);
    var hours = Math.floor((seconds % 86400) / 3600);
    var minutes = Math.floor((seconds % 3600) / 60);
    var remainder = seconds % 60;
    if (days > 0) return days + "d " + hours + "h " + minutes + "m";
    if (hours > 0) return hours + "h " + minutes + "m " + remainder + "s";
    if (minutes > 0) return minutes + "m " + remainder + "s";
    return remainder + "s";
  }
  function startCountdowns() {
    var nodes = document.querySelectorAll("[data-countdown]");
    if (countdownTimer) clearInterval(countdownTimer);
    if (!nodes.length) return;
    function tick() {
      nodes.forEach(function (node) {
        node.textContent = countdownText(node.getAttribute("data-countdown"));
      });
    }
    tick();
    countdownTimer = setInterval(tick, 1000);
  }

  function readStored(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (error) {
      return fallback;
    }
  }
  function writeStored(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (error) {}
  }
  function timeframeLayerDefaults(timeframe) {
    var defaults = {};
    Object.keys(layerDefaults).forEach(function (key) {
      defaults[key] = layerDefaults[key];
    });
    if (strategyTimeframes.indexOf(timeframe) < 0) defaults.swings = true;
    return defaults;
  }
  function loadLayerState(timeframe) {
    var stored = layerStored || {};
    var defaults = timeframeLayerDefaults(timeframe || "M15");
    var state = {};
    layerLabels.forEach(function (item) {
      state[item[0]] = stored[item[0]] == null ? defaults[item[0]] : !!stored[item[0]];
    });
    return state;
  }
  function setLayerTimeframe(timeframe) {
    layerState = loadLayerState(timeframe);
    renderLayerControls();
  }
  function copyOverlay(item) {
    var copy = {};
    Object.keys(item || {}).forEach(function (key) { copy[key] = item[key]; });
    return copy;
  }
  function applyLayerFilter(overlays) {
    var source = overlays || {};
    var result = { boxes: [], segments: [], markers: [], priceLines: [] };
    var boxes = source.boxes || [];
    var latestOb = null;
    boxes.forEach(function (box) {
      if (box.kind === "ORDER_BLOCK" && (latestOb == null || box.startTime > latestOb)) latestOb = box.startTime;
    });
    boxes.forEach(function (box) {
      if (box.kind === "ORDER_BLOCK" && layerState.order_blocks) {
        if (latestOb != null && box.startTime !== latestOb) return;
        var item = copyOverlay(box);
        item.title = box.label || "Order block";
        item.label = "OB";
        item.emphasis = box.startTime === latestOb;
        result.boxes.push(item);
      } else if (box.kind === "FVG" && layerState.fvg) {
        var gap = copyOverlay(box);
        gap.title = box.label || "Fair value gap";
        gap.label = "FVG";
        result.boxes.push(gap);
      }
    });
    var segments = source.segments || [];
    if (segments.length > 8) segments = segments.slice(-8);
    var latestEvent = null;
    segments.forEach(function (segment) {
      if (latestEvent == null || segment.endTime > latestEvent) latestEvent = segment.endTime;
    });
    var segmentTimes = [];
    segments.forEach(function (segment) {
      if (segmentTimes.indexOf(segment.endTime) < 0) segmentTimes.push(segment.endTime);
    });
    segmentTimes.sort(function (left, right) { return left - right; });
    var labelCutoff = segmentTimes.length > 3 ? segmentTimes[segmentTimes.length - 3] : null;
    if (layerState.structure) {
      segments.forEach(function (segment) {
        var item = copyOverlay(segment);
        item.title = segment.title || segment.label || segment.kind || "";
        item.label = segment.kind || "BOS";
        item.emphasis = segment.endTime === latestEvent;
        item.labelVisible = !!item.emphasis || (labelCutoff != null && segment.endTime >= labelCutoff);
        result.segments.push(item);
      });
    }
    var structureKinds = { BOS: true, CHOCH: true, CHoCH: true, SETUP: true, ZONE_TOUCH: true };
    var structureMarkers = (source.markers || []).filter(function (marker) {
      return structureKinds[marker.kind || ""];
    });
    var markerTimes = [];
    structureMarkers.forEach(function (marker) {
      if (marker.time != null && markerTimes.indexOf(marker.time) < 0) markerTimes.push(marker.time);
    });
    markerTimes.sort(function (left, right) { return left - right; });
    var markerCutoff = markerTimes.length > 4 ? markerTimes[markerTimes.length - 4] : null;
    (source.markers || []).forEach(function (marker) {
      var kind = marker.kind || "";
      var item = copyOverlay(marker);
      if (kind === "SWING") {
        if (!layerState.swings) return;
        item.text = "";
      } else if (kind === "TRADE_ENTRY") {
        if (!layerState.trade) return;
      } else if (structureKinds[kind]) {
        if (!layerState.structure) return;
        var recent = markerCutoff == null || (item.time != null && item.time >= markerCutoff);
        if (!recent) {
          item.text = "";
        } else if (kind === "BOS") {
          item.text = "BOS";
        } else if (kind === "CHOCH" || kind === "CHoCH") {
          item.text = "CHoCH";
        } else if (kind === "ZONE_TOUCH") {
          item.text = "Touch";
        } else if (kind === "SETUP") {
          item.text = "SETUP";
        }
      }
      result.markers.push(item);
    });
    var swings = result.markers.filter(function (marker) { return marker.kind === "SWING"; });
    if (swings.length > 24) {
      var keep = swings.slice(-24);
      result.markers = result.markers.filter(function (marker) {
        return marker.kind !== "SWING" || keep.indexOf(marker) >= 0;
      });
    }
    (source.priceLines || []).forEach(function (line) {
      var kind = line.kind || "";
      if (kind === "EQUILIBRIUM") {
        if (layerState.equilibrium) result.priceLines.push(copyOverlay(line));
      } else if (kind === "ENTRY" || kind === "STOP" || kind === "TARGET") {
        if (layerState.trade) result.priceLines.push(copyOverlay(line));
      } else {
        result.priceLines.push(copyOverlay(line));
      }
    });
    return result;
  }
  function renderLayerControls() {
    var holder = byId("chartLayers");
    if (!holder) return;
    holder.innerHTML = '<span class="chart-group-label">Layers</span>' + layerLabels.map(function (item) {
      var active = !!layerState[item[0]];
      return '<button type="button" class="layer-button" data-layer="' + item[0] + '" aria-pressed="' + (active ? "true" : "false") + '" title="' + (active ? "Hide " : "Show ") + esc(item[1]) + '">' +
        '<svg class="icon" aria-hidden="true"><use href="#' + (active ? "i-eye" : "i-eye-off") + '"></use></svg>' + esc(item[1]) + "</button>";
    }).join("");
  }
  function bindLayerControls() {
    var holder = byId("chartLayers");
    if (!holder) return;
    holder.addEventListener("click", function (event) {
      var button = event.target.closest("[data-layer]");
      if (!button) return;
      var key = button.getAttribute("data-layer");
      if (!(key in layerState)) return;
      layerState[key] = !layerState[key];
      layerStored[key] = layerState[key];
      writeStored("aeigis-chart-layers", layerStored);
      renderLayerControls();
      if (DATA.charts) renderCandlestick(DATA.charts);
    });
  }

  function renderMajorEvents() {
    var context = DATA.context || {};
    var events = context.major_events || [];
    var next = context.next_major;
    byId("majorEventsHint").textContent = events.length
      ? plural(events.length, "event") + " this week"
      : "No cached majors";
    if (!events.length && !next) {
      byId("majorEventsBanner").innerHTML = emptyState(
        "No major events are cached for this week yet. Run the context collector to refresh the calendar."
      );
      return;
    }
    var nextHtml =
      '<div class="news-banner-next"><span class="banner-label">Next major</span>' +
      '<span>No upcoming major event in the cached window.</span></div>';
    if (next) {
      nextHtml =
        '<div class="news-banner-next">' +
        '<span class="banner-label">Next major</span>' +
        '<strong>' + esc(next.title) + "</strong>" +
        '<span class="badge ' + impactClass(next.impact) + '">' + esc(next.currency) + " " + esc(next.impact) + "</span>" +
        '<span class="badge note">' + esc(next.major_kind || "MAJOR") + "</span>" +
        '<span class="countdown" data-countdown="' + esc(next.scheduled_at) + '">' + esc(countdownText(next.scheduled_at)) + "</span>" +
        '<time class="news-time" datetime="' + esc(next.scheduled_at) + '">' + esc(shortTime(next.scheduled_at)) + "</time>" +
        "</div>";
    }
    var chips = events.map(function (event) {
      return '<span class="major-chip">' +
        '<span class="badge ' + impactClass(event.impact) + '">' + esc(event.currency) + "</span>" +
        esc(event.major_kind || "MAJOR") +
        "<time>" + esc(shortTime(event.scheduled_at)) + "</time>" +
        "</span>";
    }).join("");
    byId("majorEventsBanner").innerHTML =
      '<article class="card news-banner">' +
      '<div class="news-banner-top"><p class="eyebrow">Scheduled risk</p>' +
      '<span class="hint">High-impact releases for USD, EUR, GBP and JPY</span></div>' +
      nextHtml +
      (chips ? '<div class="major-strip">' + chips + "</div>" : "") +
      "</article>";
    startCountdowns();
  }

  function renderCalendar() {
    var context = DATA.context || {};
    var events = context.news || [];
    byId("calendarHint").textContent = events.length ? plural(events.length, "event") : "No events";
    if (!events.length) {
      var note = (context.notes || [])[0] || "No cached calendar events. Run the context collector.";
      byId("calendarList").innerHTML = emptyState(note);
      return;
    }
    byId("calendarList").innerHTML = events.map(function (event) {
      var explanation = event.explanation || {};
      var forecast = event.forecast || "n/a";
      var previous = event.previous || "n/a";
      var major = event.is_major
        ? '<span class="badge major">MAJOR ' + esc(event.major_kind || "") + "</span>"
        : "";
      return '<article class="item news-item' + (event.is_major ? " major" : "") + '">' +
        '<div class="news-head">' +
        '<span class="badge ' + impactClass(event.impact) + '">' + esc(event.impact) + "</span>" +
        '<span class="badge flat">' + esc(event.currency) + "</span>" +
        '<span class="news-title">' + esc(event.title) + "</span>" +
        major +
        '<span class="news-time">' + esc(shortTime(event.scheduled_at)) + "</span>" +
        "</div>" +
        '<div class="news-values">' +
        '<span class="chip">Forecast ' + esc(forecast) + "</span>" +
        '<span class="chip">Previous ' + esc(previous) + "</span>" +
        "</div>" +
        '<div class="news-explain">' +
        '<div class="explain-row"><span class="explain-label">What it measures</span><span>' + esc(explanation.what_it_measures || "n/a") + "</span></div>" +
        '<div class="explain-row"><span class="explain-label">Why it moves the currency</span><span>' + esc(explanation.why_it_moves_currency || "n/a") + "</span></div>" +
        '<div class="explain-row"><span class="explain-label">How to read hot versus cool</span><span>' + esc(explanation.how_to_read || "n/a") + "</span></div>" +
        '<div class="explain-row"><span class="explain-label">Typical reaction</span><span>' + esc(explanation.typical_reaction || "n/a") + "</span></div>" +
        "</div>" +
        "</article>";
    }).join("");
  }

  function renderHeatmap() {
    var context = DATA.context || {};
    var heatmap = context.heatmap;
    if (!heatmap || !heatmap.coins || !heatmap.coins.length) {
      byId("heatmapHint").textContent = "No data";
      byId("heatmapPanel").innerHTML = emptyState(
        "No cached crypto snapshot. Run the context collector to fetch CoinGecko."
      );
      return;
    }
    var coins = heatmap.coins;
    byId("heatmapHint").textContent = plural(coins.length, "coin") + ", " + shortTime(heatmap.captured_at);
    var meta = [
      '<span class="chip">Vs ' + esc(String(heatmap.vs_currency || "usd").toUpperCase()) + "</span>",
      '<span class="chip">Breadth ' + esc(signedPercent(heatmap.percent_up, 1)) + " up</span>",
      '<span class="chip">Median 24h ' + esc(signedPercent(heatmap.median_change_24h)) + "</span>",
      '<span class="chip">Total cap ' + esc(compactMoney(heatmap.total_market_cap)) + "</span>",
      '<span class="chip">Captured ' + esc(shortTime(heatmap.captured_at)) + "</span>"
    ].join("");
    var grid = coins.map(function (coin) {
      var change = coin.change_24h;
      var tone = change == null ? "flat" : (change > 0 ? "up" : (change < 0 ? "down" : "flat"));
      var strength = change == null ? 0 : Math.min(1, Math.abs(change) / 8);
      var percent = change == null ? 0 : Math.round(10 + strength * 26);
      var background = change == null
        ? "var(--surface-2)"
        : (change > 0
          ? "color-mix(in srgb, var(--green) " + percent + "%, var(--surface-2))"
          : "color-mix(in srgb, var(--red) " + percent + "%, var(--surface-2))");
      return '<article class="coin ' + tone + '" style="background:' + background + '">' +
        '<div class="coin-top"><span class="coin-symbol">' + esc(coin.symbol) + "</span>" +
        '<span class="coin-change">' + esc(signedPercent(change)) + "</span></div>" +
        '<div class="coin-name" title="' + esc(coin.name) + '">' + esc(coin.name) + "</div>" +
        '<div class="coin-price">' + esc(coin.current_price == null ? "n/a" : "$" + priceFormatter.format(coin.current_price)) + "</div>" +
        "</article>";
    }).join("");
    byId("heatmapPanel").innerHTML =
      '<div class="heatmap-meta">' + meta + "</div>" +
      '<p class="breadth-read">' + esc(heatmap.breadth_read || "No breadth read.") + "</p>" +
      '<div class="heatmap-grid">' + grid + "</div>";
  }

  function renderHeader() {
    var meta = DATA.meta;
    var windowText = meta.data_start && meta.data_end
      ? "Session " + shortTime(meta.data_start) + " to " + shortTime(meta.data_end)
      : "Session window not recorded";
    var lede = meta.classification || "Forward paper session from local SQLite journal and report JSON.";
    byId("lede").textContent = lede;
    byId("modeChip").innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-clock"></use></svg>' + esc(meta.mode);
    var symbols = (meta.symbols || []).map(displaySymbol).join(", ") || "No symbols";
    var chips = [
      ['<svg class="icon" aria-hidden="true"><use href="#i-layers"></use></svg>', meta.status],
      ['<svg class="icon" aria-hidden="true"><use href="#i-target"></use></svg>', symbols],
      ['<svg class="icon" aria-hidden="true"><use href="#i-clock"></use></svg>', windowText]
    ];
    var html = chips.map(function (item) {
      return '<span class="chip">' + item[0] + esc(item[1]) + "</span>";
    }).join("");
    html += '<span class="chip session" title="' + esc(meta.session_id) + '">' + esc(truncate(meta.session_id, 34)) + "</span>";
    byId("heroPanel").innerHTML = html;
  }

  function renderKpis() {
    var k = DATA.kpis;
    var items = [
      { icon: "i-wallet", label: "Net P&L", value: signedMoney(k.net_pnl), cls: tone(k.net_pnl), sub: plural(k.wins, "win") + ", " + plural(k.losses, "loss", "losses") },
      { icon: "i-target", label: "Win rate", value: percentFromRatio(k.win_rate), cls: "neutral", sub: plural(k.wins, "win") + " of " + plural(k.trades, "closed trade") },
      { icon: "i-list", label: "Trades", value: String(k.trades), cls: "neutral", sub: k.open_trades ? plural(k.open_trades, "open trade") : plural(k.trades, "closed trade") },
      { icon: "i-down", label: "Max drawdown", value: percentValue(k.max_drawdown_pct), cls: "negative", sub: money(k.max_drawdown) + " amount" },
      { icon: "i-scale", label: "Profit factor", value: k.profit_factor == null ? "n/a" : number(k.profit_factor), cls: tone(k.profit_factor), sub: "gross profit / gross loss" },
      { icon: "i-r", label: "Average R", value: rValue(k.avg_r), cls: tone(k.avg_r), sub: "closed trades" }
    ];
    byId("kpiGrid").innerHTML = items.map(function (item) {
      return '<article class="card kpi">' +
        '<div class="kpi-top"><svg class="icon" aria-hidden="true"><use href="#' + item.icon + '"></use></svg><span>' + esc(item.label) + "</span></div>" +
        '<div class="kpi-value ' + item.cls + '">' + esc(item.value) + "</div>" +
        '<div class="kpi-sub">' + esc(item.sub) + "</div>" +
        "</article>";
    }).join("");
  }

  function decisionClass(decision) {
    var value = String(decision || "").toUpperCase();
    if (value === "TRADE") return "ok";
    if (value === "REJECTED") return "bad";
    if (value === "MARKET_CLOSED" || value === "STALE_DATA") return "note";
    return "flat";
  }

  function decisionLabel(decision) {
    return String(decision || "UNKNOWN").replace(/_/g, " ");
  }

  function evidenceDecisionsText(decisions) {
    decisions = decisions || {};
    return "T " + (decisions.TRADE || 0) +
      " / NT " + (decisions.NO_TRADE || 0) +
      " / R " + (decisions.REJECTED || 0) +
      " / MC " + (decisions.MARKET_CLOSED || 0) +
      " / SD " + (decisions.STALE_DATA || 0);
  }

  function renderEvidence() {
    var hint = byId("evidenceHint");
    if (!hint) return;
    var evidence = DATA.evidence || {};
    var totals = evidence.totals || {};
    var decisions = totals.decisions || {};
    var paper = evidence.paper_trades || {};
    var performance = evidence.performance || {};
    var recent = evidence.recent_evaluations || [];
    var open = evidence.open_trades || [];
    var symbols = evidence.by_symbol || [];
    var totalEvaluations = totals.evaluations || 0;
    var totalTrades = paper.total || 0;
    hint.textContent = evidence.available
      ? (totalEvaluations ? plural(totalEvaluations, "evaluation") : "No evaluations yet")
      : "No evidence db";
    if (!evidence.available || (!totalEvaluations && !totalTrades)) {
      var message = evidence.message || "No live evidence recorded yet. Run python -m aeigis.evidence --once to populate data/evidence.db.";
      byId("evidenceKpis").innerHTML = emptyState(message);
      byId("evidenceDecisions").innerHTML = "";
      byId("evidenceOpen").innerHTML = "";
      byId("evidenceSymbols").innerHTML = "";
      return;
    }
    var items = [
      { icon: "i-search", label: "Evaluations", value: String(totalEvaluations), cls: "neutral", sub: plural(totals.setups || 0, "setup") + ", " + plural(totals.no_setup || 0, "no setup") },
      { icon: "i-check", label: "Approved trades", value: String(decisions.TRADE || 0), cls: "positive", sub: plural(decisions.REJECTED || 0, "rejected") },
      { icon: "i-clock", label: "Market closed", value: String(decisions.MARKET_CLOSED || 0), cls: "neutral", sub: plural(decisions.STALE_DATA || 0, "stale") },
      { icon: "i-list", label: "Paper trades", value: String(paper.open || 0) + " / " + String(paper.closed || 0), cls: "neutral", sub: "open / closed" },
      { icon: "i-wallet", label: "Closed net P&L", value: signedMoney(performance.net_pnl), cls: tone(performance.net_pnl), sub: plural(performance.wins || 0, "win") + ", " + plural(performance.losses || 0, "loss", "losses") },
      { icon: "i-target", label: "Closed win rate", value: percentFromRatio(performance.win_rate), cls: "neutral", sub: plural(paper.closed || 0, "closed trade") }
    ];
    byId("evidenceKpis").innerHTML = items.map(function (item) {
      return '<article class="card kpi">' +
        '<div class="kpi-top"><svg class="icon" aria-hidden="true"><use href="#' + item.icon + '"></use></svg><span>' + esc(item.label) + "</span></div>" +
        '<div class="kpi-value ' + item.cls + '">' + esc(item.value) + "</div>" +
        '<div class="kpi-sub">' + esc(item.sub) + "</div>" +
        "</article>";
    }).join("");

    if (!recent.length) {
      byId("evidenceDecisions").innerHTML = emptyState("No recent evaluations recorded yet.");
    } else {
      var decisionRows = recent.map(function (row) {
        return "<tr>" +
          '<td data-label="Time"><span title="' + esc(fullTime(row.as_of)) + '">' + esc(shortTime(row.as_of)) + "</span></td>" +
          '<td data-label="Symbol"><span class="sym">' + esc(displaySymbol(row.symbol)) + "</span></td>" +
          '<td data-label="Timeframe">' + esc(row.timeframe || "n/a") + "</td>" +
          '<td data-label="Bias">' + esc(row.bias || "n/a") + "</td>" +
          '<td data-label="Decision"><span class="badge ' + decisionClass(row.decision) + '">' + esc(decisionLabel(row.decision)) + "</span></td>" +
          '<td data-label="Reason"><span title="' + esc(row.reason) + '">' + esc(truncate(row.reason, 120)) + "</span></td>" +
          "</tr>";
      }).join("");
      byId("evidenceDecisions").innerHTML =
        '<div class="card table-wrap"><table><caption>Recent evidence decisions</caption>' +
        '<thead><tr><th>Time</th><th>Symbol</th><th>TF</th><th>Bias</th><th>Decision</th><th>Reason</th></tr></thead>' +
        "<tbody>" + decisionRows + "</tbody></table></div>";
    }

    if (!open.length) {
      byId("evidenceOpen").innerHTML = emptyState("No open paper trades right now.");
    } else {
      var openRows = open.map(function (trade) {
        return "<tr>" +
          '<td data-label="Symbol"><span class="sym">' + esc(displaySymbol(trade.symbol)) + "</span></td>" +
          '<td data-label="Side"><span class="badge ' + sideClass(trade.side) + '">' + esc(trade.side) + "</span></td>" +
          '<td class="numeric mono" data-label="Entry">' + esc(trade.entry || "n/a") + "</td>" +
          '<td class="numeric mono" data-label="SL">' + esc(trade.stop_loss || "n/a") + "</td>" +
          '<td class="numeric mono" data-label="TP">' + esc(trade.take_profit || "n/a") + "</td>" +
          '<td class="numeric mono" data-label="Size">' + esc(trade.size || "n/a") + "</td>" +
          '<td class="numeric mono" data-label="Mark">' + esc(trade.last_price || "n/a") + "</td>" +
          '<td data-label="Status"><span class="badge open">' + esc(trade.status) + "</span></td>" +
          "</tr>";
      }).join("");
      byId("evidenceOpen").innerHTML =
        '<div class="card table-wrap"><table><caption>Open evidence paper trades</caption>' +
        '<thead><tr><th>Symbol</th><th>Side</th><th class="numeric">Entry</th><th class="numeric">SL</th><th class="numeric">TP</th><th class="numeric">Size</th><th class="numeric">Mark</th><th>Status</th></tr></thead>' +
        "<tbody>" + openRows + "</tbody></table></div>";
    }

    if (!symbols.length) {
      byId("evidenceSymbols").innerHTML = emptyState("No per symbol evidence recorded yet.");
    } else {
      var symbolRows = symbols.map(function (row) {
        return "<tr>" +
          '<td data-label="Symbol"><span class="sym">' + esc(displaySymbol(row.symbol)) + "</span></td>" +
          '<td class="numeric" data-label="Evaluations">' + esc(row.evaluations) + "</td>" +
          '<td class="numeric" data-label="Setups">' + esc(row.setups) + "</td>" +
          '<td class="numeric" data-label="Trades">' + esc(row.trades) + "</td>" +
          '<td class="numeric" data-label="Open">' + esc(row.open) + "</td>" +
          '<td class="numeric" data-label="Closed">' + esc(row.closed) + "</td>" +
          '<td class="numeric" data-label="Win rate">' + esc(percentFromRatio(row.win_rate)) + "</td>" +
          '<td class="numeric ' + tone(row.net_pnl) + '" data-label="Net P&amp;L">' + esc(signedMoney(row.net_pnl)) + "</td>" +
          '<td class="mono" data-label="Decisions">' + esc(evidenceDecisionsText(row.decisions)) + "</td>" +
          "</tr>";
      }).join("");
      byId("evidenceSymbols").innerHTML =
        '<div class="card table-wrap"><table><caption>Evidence by symbol</caption>' +
        '<thead><tr><th>Symbol</th><th class="numeric">Evaluations</th><th class="numeric">Setups</th><th class="numeric">Trades</th><th class="numeric">Open</th><th class="numeric">Closed</th><th class="numeric">Win rate</th><th class="numeric">Net P&amp;L</th><th>Decisions</th></tr></thead>' +
        "<tbody>" + symbolRows + "</tbody></table></div>";
    }
  }

  function renderTcr() {
    var tcr = DATA.tcr || { available: false };
    var hint = byId("tcrBacktestHint");
    if (!tcr.available) {
      hint.textContent = "no report";
      byId("tcrKpis").innerHTML = emptyState("No TCR backtest report found. Run python -m aeigis.backtest --tcr --report-dir reports to generate one.");
      byId("tcrSymbols").innerHTML = "";
      byId("tcrTrades").innerHTML = "";
      byId("tcrEquityChart").innerHTML = chartEmptyHtml("No TCR report", "Reports are written to the reports directory by the backtest runner.");
      return;
    }
    var k = tcr.kpis || {};
    var period = tcr.days ? plural(tcr.days, "day") + " " + shortTime(tcr.period_start) + " to " + shortTime(tcr.period_end) : "recent window";
    hint.textContent = period + (tcr.report_file ? " / " + tcr.report_file : "");
    var items = [
      { icon: "i-list", label: "Trades", value: String(k.trades == null ? 0 : k.trades), cls: "neutral", sub: plural(k.wins || 0, "win") + ", " + plural(k.losses || 0, "loss", "losses") },
      { icon: "i-target", label: "Win rate", value: percentFromRatio(k.win_rate), cls: "neutral", sub: "closed trades" },
      { icon: "i-scale", label: "Profit factor", value: k.profit_factor == null ? "n/a" : number(k.profit_factor), cls: tone(k.profit_factor), sub: "gross profit / gross loss" },
      { icon: "i-r", label: "Average R", value: rValue(k.avg_r), cls: tone(k.avg_r), sub: "closed trades" },
      { icon: "i-wallet", label: "Net P&L", value: signedMoney(k.net_pnl), cls: tone(k.net_pnl), sub: "starting " + money(k.initial_balance) },
      { icon: "i-down", label: "Max drawdown", value: money(k.max_drawdown), cls: "negative", sub: percentValue(k.max_drawdown_pct) + " of peak" }
    ];
    byId("tcrKpis").innerHTML = items.map(function (item) {
      return '<article class="card kpi">' +
        '<div class="kpi-top"><svg class="icon" aria-hidden="true"><use href="#' + item.icon + '"></use></svg><span>' + esc(item.label) + "</span></div>" +
        '<div class="kpi-value ' + item.cls + '">' + esc(item.value) + "</div>" +
        '<div class="kpi-sub">' + esc(item.sub) + "</div>" +
        "</article>";
    }).join("");

    var symbols = tcr.by_symbol || [];
    if (!symbols.length) {
      byId("tcrSymbols").innerHTML = emptyState("No symbol breakdown in this TCR report.");
    } else {
      var symbolRows = symbols.map(function (row) {
        return "<tr>" +
          '<td data-label="Symbol"><span class="sym">' + esc(displaySymbol(row.symbol)) + "</span></td>" +
          '<td class="numeric" data-label="Trades">' + esc(row.trades) + "</td>" +
          '<td class="numeric" data-label="Wins">' + esc(row.wins) + "</td>" +
          '<td class="numeric" data-label="Losses">' + esc(row.losses) + "</td>" +
          '<td class="numeric" data-label="Win rate">' + esc(percentFromRatio(row.win_rate)) + "</td>" +
          '<td class="numeric" data-label="Profit factor">' + esc(row.profit_factor == null ? "n/a" : number(row.profit_factor)) + "</td>" +
          '<td class="numeric" data-label="Average R">' + esc(rValue(row.avg_r)) + "</td>" +
          '<td class="numeric ' + tone(row.net_pnl) + '" data-label="Net P&amp;L">' + esc(signedMoney(row.net_pnl)) + "</td>" +
          '<td class="numeric" data-label="Max drawdown">' + esc(money(row.max_drawdown)) + "</td>" +
          "</tr>";
      }).join("");
      byId("tcrSymbols").innerHTML =
        '<div class="card table-wrap"><table><caption>TCR by symbol</caption>' +
        '<thead><tr><th>Symbol</th><th class="numeric">Trades</th><th class="numeric">Wins</th><th class="numeric">Losses</th><th class="numeric">Win rate</th><th class="numeric">Profit factor</th><th class="numeric">Average R</th><th class="numeric">Net P&amp;L</th><th class="numeric">Max drawdown</th></tr></thead>' +
        "<tbody>" + symbolRows + "</tbody></table></div>";
    }

    renderTcrEquity(tcr.equity || []);

    var trades = tcr.trades || [];
    if (!trades.length) {
      byId("tcrTrades").innerHTML = emptyState("No trades in this TCR report window.");
      return;
    }
    var tradeRows = trades.map(function (trade) {
      return "<tr>" +
        '<td data-label="Entry time"><span title="' + esc(fullTime(trade.entry_time)) + '">' + esc(shortTime(trade.entry_time)) + "</span></td>" +
        '<td data-label="Symbol"><span class="sym">' + esc(displaySymbol(trade.symbol)) + "</span></td>" +
        '<td data-label="Side"><span class="badge ' + sideClass(trade.side) + '">' + esc(trade.side) + "</span></td>" +
        '<td class="numeric mono" data-label="Entry">' + esc(trade.entry_price) + "</td>" +
        '<td class="numeric mono" data-label="Exit">' + esc(trade.exit_price) + "</td>" +
        '<td data-label="Exit reason">' + esc(trade.exit_reason) + "</td>" +
        '<td class="numeric" data-label="R">' + esc(rValue(trade.r_multiple)) + "</td>" +
        '<td class="numeric ' + tone(trade.net_pnl) + '" data-label="Net P&amp;L">' + esc(signedMoney(trade.net_pnl)) + "</td>" +
        "</tr>";
    }).join("");
    byId("tcrTrades").innerHTML =
      '<div class="card table-wrap"><table><caption>TCR trades</caption>' +
      '<thead><tr><th>Entry time</th><th>Symbol</th><th>Side</th><th class="numeric">Entry</th><th class="numeric">Exit</th><th>Exit reason</th><th class="numeric">R</th><th class="numeric">Net P&amp;L</th></tr></thead>' +
      "<tbody>" + tradeRows + "</tbody></table></div>";
  }

  function renderTcrEquity(points) {
    var holder = byId("tcrEquityChart");
    if (!points || points.length < 2) {
      holder.innerHTML = chartEmptyHtml("No equity points", "The TCR report has no closed trades in this window.");
      return;
    }
    var width = Math.max(280, Math.round(holder.clientWidth || 720));
    var height = Math.max(190, Math.round(holder.clientHeight || 240));
    var pad = { left: 58, right: 16, top: 16, bottom: 28 };
    var values = [];
    for (var i = 0; i < points.length; i += 1) {
      if (points[i].equity != null) values.push(points[i].equity);
    }
    if (!values.length) {
      holder.innerHTML = chartEmptyHtml("No equity points", "The TCR report has no closed trades in this window.");
      return;
    }
    var min = values[0];
    var max = values[0];
    for (var j = 1; j < values.length; j += 1) {
      if (values[j] < min) min = values[j];
      if (values[j] > max) max = values[j];
    }
    var span = max - min || 1;
    var x = function (index) {
      return pad.left + (points.length <= 1 ? 0 : index / (points.length - 1) * (width - pad.left - pad.right));
    };
    var y = function (value) {
      return pad.top + (1 - (value - min) / span) * (height - pad.top - pad.bottom);
    };
    var line = points.map(function (point, index) { return x(index).toFixed(1) + "," + y(point.equity).toFixed(1); }).join(" ");
    var area = "M " + x(0).toFixed(1) + " " + (height - pad.bottom) + " L " + line.replace(/ /g, " L ") + " L " + x(points.length - 1).toFixed(1) + " " + (height - pad.bottom) + " Z";
    var accent = css("--accent");
    var border = css("--border");
    var muted = css("--muted");
    var text = css("--text");
    var parts = [];
    parts.push('<svg viewBox="0 0 ' + width + " " + height + '" role="img" aria-label="TCR equity curve" preserveAspectRatio="xMidYMid meet">');
    parts.push('<defs><linearGradient id="tcrEquityFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="' + accent + '" stop-opacity="0.26"/><stop offset="1" stop-color="' + accent + '" stop-opacity="0"/></linearGradient></defs>');
    for (var grid = 0; grid < 4; grid += 1) {
      var gy = pad.top + grid / 3 * (height - pad.top - pad.bottom);
      var gv = max - grid / 3 * span;
      parts.push('<line x1="' + pad.left + '" y1="' + gy.toFixed(1) + '" x2="' + (width - pad.right) + '" y2="' + gy.toFixed(1) + '" stroke="' + border + '" stroke-width="1"/>');
      parts.push('<text x="' + (pad.left - 8) + '" y="' + (gy + 4).toFixed(1) + '" text-anchor="end" fill="' + muted + '" font-size="10" font-family="Inter, system-ui, sans-serif">' + esc(numberFormatter.format(gv)) + "</text>");
    }
    parts.push('<path d="' + area + '" fill="url(#tcrEquityFill)"/>');
    parts.push('<polyline points="' + line + '" fill="none" stroke="' + accent + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>');
    parts.push('<text x="' + pad.left + '" y="' + (height - 8) + '" fill="' + text + '" font-size="10" font-family="Inter, system-ui, sans-serif">' + esc(shortTime(points[0].time)) + "</text>");
    parts.push('<text x="' + (width - pad.right) + '" y="' + (height - 8) + '" text-anchor="end" fill="' + text + '" font-size="10" font-family="Inter, system-ui, sans-serif">' + esc(shortTime(points[points.length - 1].time)) + "</text>");
    parts.push("</svg>");
    holder.innerHTML = parts.join("");
  }


  function renderTrades() {
    var rows = DATA.trades;
    byId("tradesHint").textContent = plural(rows.length, "trade");
    if (!rows.length) {
      byId("tradesArea").innerHTML = emptyState("No paper trades recorded for this session yet.");
      return;
    }
    var body = rows.map(function (trade) {
      var outcome = esc(trade.outcome) + (trade.exit_reason ? " / " + esc(trade.exit_reason) : "");
      return "<tr>" +
        '<td data-label="Symbol"><span class="sym">' + esc(displaySymbol(trade.symbol)) + "</span></td>" +
        '<td data-label="Side"><span class="badge ' + sideClass(trade.side) + '">' + esc(trade.side) + "</span></td>" +
        '<td class="numeric mono" data-label="Entry">' + esc(trade.entry) + "</td>" +
        '<td class="numeric mono" data-label="SL">' + esc(trade.stop) + "</td>" +
        '<td class="numeric mono" data-label="TP">' + esc(trade.target) + "</td>" +
        '<td class="numeric mono" data-label="Size">' + esc(trade.size) + "</td>" +
        '<td class="numeric" data-label="R">' + esc(rValue(trade.r)) + "</td>" +
        '<td data-label="Outcome"><span class="badge ' + outcomeClass(trade.outcome) + '">' + outcome + "</span></td>" +
        '<td data-label="Time"><span title="' + esc(fullTime(trade.time)) + '">' + esc(shortTime(trade.time)) + "</span></td>" +
        "</tr>";
    }).join("");
    byId("tradesArea").innerHTML =
      '<div class="card table-wrap"><table><caption>Trades</caption>' +
      "<thead><tr><th>Symbol</th><th>Side</th><th class=\"numeric\">Entry</th><th class=\"numeric\">SL</th><th class=\"numeric\">TP</th><th class=\"numeric\">Size</th><th class=\"numeric\">R</th><th>Outcome</th><th>Time</th></tr></thead>" +
      "<tbody>" + body + "</tbody></table></div>";
  }

  function renderBreakdownShell() {
    var dimensions = [
      ["symbol", "By symbol"],
      ["session", "By session"],
      ["setup", "By setup"]
    ];
    byId("breakdownGrid").innerHTML = dimensions.map(function (dimension) {
      var key = dimension[0];
      var title = dimension[1];
      var rows = DATA.breakdowns[key] || [];
      return '<article class="card dimension">' +
        '<div class="dimension-head"><h3>' + esc(title) + "</h3><span>" + plural(rows.length, "group") + "</span></div>" +
        '<div class="chart-pair">' +
        '<div class="chart-block"><h4>Win rate</h4><div class="chart small" id="chart-' + key + '-win" role="img" aria-label="' + esc(title) + ' win rate"></div></div>' +
        '<div class="chart-block"><h4>Average R</h4><div class="chart small" id="chart-' + key + '-r" role="img" aria-label="' + esc(title) + ' average R"></div></div>' +
        "</div></article>";
    }).join("");
  }

  function destroyCharts() {
    charts.forEach(function (chart) {
      try { chart.destroy(); } catch (error) {}
    });
    charts = [];
  }

  function emptyChart(holder, text) {
    holder.innerHTML = chartEmptyHtml("Nothing to plot yet", text);
  }

  function drawBarChart(id, labels, values, type) {
    var holder = byId(id);
    if (!holder) return;
    if (!labels.length) {
      emptyChart(holder, "No closed trades to group.");
      return;
    }
    var usable = labels.map(function (label) { return truncate(label, 30); });
    if (typeof Chart === "undefined") {
      fallbackBars(holder, usable, values, type);
      return;
    }
    holder.innerHTML = "";
    var canvas = document.createElement("canvas");
    holder.appendChild(canvas);
    var border = css("--border");
    var text = css("--text");
    var muted = css("--muted");
    var accent = css("--accent");
    var green = css("--green");
    var red = css("--red");
    var colors = values.map(function (value) {
      if (value == null) return muted;
      if (type === "r") return value >= 0 ? green : red;
      return accent;
    });
    var chart = new Chart(canvas, {
      type: "bar",
      data: {
        labels: usable,
        datasets: [{
          data: values.map(function (value) { return value == null ? 0 : value; }),
          backgroundColor: colors,
          borderColor: colors,
          borderWidth: 0,
          borderRadius: 6,
          borderSkipped: false,
          barPercentage: 0.72,
          categoryPercentage: 0.82,
          maxBarThickness: 22
        }]
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 420 },
        plugins: {
          legend: { display: false },
          tooltip: {
            displayColors: false,
            callbacks: {
              label: function (context) {
                var value = values[context.dataIndex];
                if (value == null) return "n/a";
                return type === "percent" ? Number(value).toFixed(1) + "%" : Number(value).toFixed(2) + " R";
              }
            }
          }
        },
        scales: {
          x: {
            beginAtZero: true,
            grid: { color: border, drawBorder: false },
            border: { display: false },
            ticks: {
              color: muted,
              font: { size: 10 },
              callback: function (value) { return type === "percent" ? value + "%" : value; }
            }
          },
          y: {
            grid: { display: false },
            border: { display: false },
            ticks: { color: text, font: { size: 11 }, autoSkip: false }
          }
        }
      }
    });
    charts.push(chart);
  }

  function fallbackBars(holder, labels, values, type) {
    holder.innerHTML = "";
    var width = Math.max(260, Math.round(holder.clientWidth || 560));
    var rowHeight = 30;
    var height = Math.max(170, labels.length * rowHeight + 28);
    var left = Math.min(150, Math.max(82, Math.round(width * 0.36)));
    var right = 64;
    var top = 8;
    var plotWidth = Math.max(40, width - left - right);
    var maxValue = type === "percent" ? 100 : 1;
    values.forEach(function (value) {
      if (value != null) maxValue = Math.max(maxValue, Math.abs(value));
    });
    var accent = css("--accent");
    var green = css("--green");
    var red = css("--red");
    var border = css("--border");
    var muted = css("--muted");
    var text = css("--text");
    var parts = [];
    parts.push('<svg viewBox="0 0 ' + width + " " + height + '" role="img" aria-label="Breakdown chart" preserveAspectRatio="xMidYMid meet">');
    for (var i = 0; i < labels.length; i += 1) {
      var y = top + i * rowHeight;
      var value = values[i];
      var barWidth = value == null ? 0 : Math.max(2, Math.abs(value) / maxValue * plotWidth);
      var color = value == null ? muted : (type === "r" ? (value >= 0 ? green : red) : accent);
      parts.push('<text x="' + (left - 8) + '" y="' + (y + 16) + '" text-anchor="end" fill="' + text + '" font-size="11" font-family="Inter, system-ui, sans-serif">' + esc(labels[i]) + "</text>");
      parts.push('<rect x="' + left + '" y="' + (y + 4) + '" width="' + plotWidth + '" height="16" rx="5" fill="' + border + '" opacity="0.45"/>');
      if (barWidth > 0) parts.push('<rect x="' + left + '" y="' + (y + 4) + '" width="' + barWidth.toFixed(1) + '" height="16" rx="5" fill="' + color + '"/>');
      var label = value == null ? "n/a" : (type === "percent" ? Number(value).toFixed(1) + "%" : Number(value).toFixed(2) + " R");
      parts.push('<text x="' + Math.min(width - right, left + barWidth + 6) + '" y="' + (y + 16) + '" fill="' + muted + '" font-size="10" font-family="Inter, system-ui, sans-serif">' + esc(label) + "</text>");
    }
    parts.push("</svg>");
    holder.innerHTML = parts.join("");
  }

  function renderEquityChart() {
    var holder = byId("equityChart");
    var points = DATA.equity || [];
    byId("equityRange").textContent = points.length
      ? shortTime(points[0].time) + " to " + shortTime(points[points.length - 1].time)
      : "No points";
    if (!points.length) {
      emptyChart(holder, "No equity points recorded.");
      return;
    }
    if (typeof Chart === "undefined") {
      fallbackEquity(holder, points);
      return;
    }
    holder.innerHTML = "";
    var canvas = document.createElement("canvas");
    holder.appendChild(canvas);
    var accent = css("--accent");
    var accentSoft = css("--accent-soft");
    var border = css("--border");
    var text = css("--text");
    var muted = css("--muted");
    var chart = new Chart(canvas, {
      type: "line",
      data: {
        labels: points.map(function (point) { return shortTime(point.time); }),
        datasets: [{
          data: points.map(function (point) { return point.equity; }),
          borderColor: accent,
          backgroundColor: accentSoft,
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 3,
          pointHoverBackgroundColor: accent,
          fill: true,
          tension: 0.24
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        animation: { duration: 500 },
        plugins: {
          legend: { display: false },
          tooltip: {
            displayColors: false,
            callbacks: {
              title: function (items) { return items.length ? fullTime(points[items[0].dataIndex].time) : ""; },
              label: function (context) { return "Equity " + money(context.parsed.y); }
            }
          }
        },
        scales: {
          x: {
            grid: { display: false },
            border: { display: false },
            ticks: { color: muted, maxTicksLimit: 6, maxRotation: 0, font: { size: 10 } }
          },
          y: {
            grid: { color: border, drawBorder: false },
            border: { display: false },
            ticks: { color: text, font: { size: 10 }, callback: function (value) { return numberFormatter.format(value); } }
          }
        }
      }
    });
    charts.push(chart);
  }

  function fallbackEquity(holder, points) {
    holder.innerHTML = "";
    var width = Math.max(280, Math.round(holder.clientWidth || 720));
    var height = Math.max(220, Math.round(holder.clientHeight || 300));
    var pad = { left: 58, right: 16, top: 16, bottom: 28 };
    var values = [];
    for (var i = 0; i < points.length; i += 1) {
      if (points[i].equity != null) values.push(points[i].equity);
    }
    if (!values.length) {
      emptyChart(holder, "No equity points recorded.");
      return;
    }
    var min = values[0];
    var max = values[0];
    for (var j = 1; j < values.length; j += 1) {
      if (values[j] < min) min = values[j];
      if (values[j] > max) max = values[j];
    }
    var span = max - min || 1;
    var x = function (index) {
      return pad.left + (points.length <= 1 ? 0 : index / (points.length - 1) * (width - pad.left - pad.right));
    };
    var y = function (value) {
      return pad.top + (1 - (value - min) / span) * (height - pad.top - pad.bottom);
    };
    var line = points.map(function (point, index) { return x(index).toFixed(1) + "," + y(point.equity).toFixed(1); }).join(" ");
    var area = "M " + x(0).toFixed(1) + " " + (height - pad.bottom) + " L " + line.replace(/ /g, " L ") + " L " + x(points.length - 1).toFixed(1) + " " + (height - pad.bottom) + " Z";
    var accent = css("--accent");
    var border = css("--border");
    var muted = css("--muted");
    var text = css("--text");
    var parts = [];
    parts.push('<svg viewBox="0 0 ' + width + " " + height + '" role="img" aria-label="Equity curve" preserveAspectRatio="xMidYMid meet">');
    parts.push('<defs><linearGradient id="equityFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="' + accent + '" stop-opacity="0.28"/><stop offset="1" stop-color="' + accent + '" stop-opacity="0"/></linearGradient></defs>');
    for (var grid = 0; grid < 4; grid += 1) {
      var gy = pad.top + grid / 3 * (height - pad.top - pad.bottom);
      var gv = max - grid / 3 * span;
      parts.push('<line x1="' + pad.left + '" y1="' + gy.toFixed(1) + '" x2="' + (width - pad.right) + '" y2="' + gy.toFixed(1) + '" stroke="' + border + '" stroke-width="1"/>');
      parts.push('<text x="' + (pad.left - 8) + '" y="' + (gy + 4).toFixed(1) + '" text-anchor="end" fill="' + muted + '" font-size="10" font-family="Inter, system-ui, sans-serif">' + esc(numberFormatter.format(gv)) + "</text>");
    }
    parts.push('<path d="' + area + '" fill="url(#equityFill)"/>');
    parts.push('<polyline points="' + line + '" fill="none" stroke="' + accent + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>');
    parts.push('<text x="' + pad.left + '" y="' + (height - 8) + '" fill="' + text + '" font-size="10" font-family="Inter, system-ui, sans-serif">' + esc(shortTime(points[0].time)) + "</text>");
    parts.push('<text x="' + (width - pad.right) + '" y="' + (height - 8) + '" text-anchor="end" fill="' + text + '" font-size="10" font-family="Inter, system-ui, sans-serif">' + esc(shortTime(points[points.length - 1].time)) + "</text>");
    parts.push("</svg>");
    holder.innerHTML = parts.join("");
  }

  function renderBreakdownCharts() {
    ["symbol", "session", "setup"].forEach(function (key) {
      var rows = DATA.breakdowns[key] || [];
      var labels = rows.map(function (row) { return row.label; });
      var winRates = rows.map(function (row) { return row.win_rate == null ? null : row.win_rate * 100; });
      var avgR = rows.map(function (row) { return row.avg_r; });
      drawBarChart("chart-" + key + "-win", labels, winRates, "percent");
      drawBarChart("chart-" + key + "-r", labels, avgR, "r");
    });
  }

  function renderRejected() {
    var items = DATA.rejected || [];
    byId("rejectedHint").textContent = plural(items.length, "setup");
    if (!items.length) {
      byId("rejectedList").innerHTML = emptyState("No rejected setups recorded for this session yet.");
      return;
    }
    byId("rejectedList").innerHTML = items.map(function (item) {
      var checks = (item.checks || []).map(function (check) {
        return '<span class="chip">' + esc(check) + "</span>";
      }).join("");
      return '<article class="item">' +
        '<div class="item-head"><span class="item-title">' + esc(item.symbol) + "</span>" +
        '<span class="badge ' + sideClass(item.side) + '">' + esc(item.side) + "</span>" +
        '<span class="badge bad">' + esc(item.outcome) + "</span>" +
        '<span class="item-time">' + esc(shortTime(item.time)) + "</span></div>" +
        '<p class="item-body">' + esc(item.reason) + "</p>" +
        '<div class="item-meta"><span class="chip">' + esc(item.setup) + "</span>" + checks + "</div>" +
        "</article>";
    }).join("");
  }

  function renderMissed() {
    var items = DATA.missed || [];
    byId("missedHint").textContent = plural(items.length, "item");
    if (!items.length) {
      byId("missedList").innerHTML = emptyState("No missed opportunities recorded for this session yet.");
      return;
    }
    byId("missedList").innerHTML = items.map(function (item) {
      return '<article class="item">' +
        '<div class="item-head"><span class="item-title">' + esc(item.symbol) + "</span>" +
        '<span class="badge ' + sideClass(item.side) + '">' + esc(item.side) + "</span>" +
        '<span class="badge note">' + esc(item.reason_code) + "</span>" +
        '<span class="item-time">' + esc(shortTime(item.time)) + "</span></div>" +
        '<p class="item-body">' + esc(item.detail) + "</p>" +
        '<div class="item-meta">' +
        '<span class="chip">' + esc(item.setup) + "</span>" +
        '<span class="chip">Entry ' + esc(item.entry) + "</span>" +
        '<span class="chip">SL ' + esc(item.stop) + "</span>" +
        '<span class="chip">TP ' + esc(item.target) + "</span>" +
        "</div></article>";
    }).join("");
  }

  function renderQuality() {
    var quality = DATA.quality;
    if (!quality) {
      byId("qualityGrid").innerHTML = emptyState("No report JSON found. Add a report to the reports directory for data quality badges.");
      byId("qualityDetail").innerHTML = "";
      return;
    }
    var items = [
      { icon: "i-alert", label: "Missing bars", value: String(quality.gaps), cls: quality.gaps ? "note" : "ok", note: quality.gaps ? "Calendar gaps in report series" : "No gaps recorded" },
      { icon: "i-db", label: "Zero volume", value: String(quality.zero_volume), cls: quality.zero_volume ? "note" : "ok", note: quality.total_candles ? percentValue(quality.zero_volume_pct) + " of candles" : "No candle total" },
      { icon: "i-check", label: "Validation issues", value: String(quality.validation_failures), cls: quality.validation_failures ? "bad" : "ok", note: quality.validation_failures ? "Candle checks failed" : "All candle checks passed" },
      { icon: "i-bars", label: "Candles", value: String(quality.total_candles), cls: "neutral", note: "Reported bars" }
    ];
    byId("qualityGrid").innerHTML = items.map(function (item) {
      return '<article class="card quality">' +
        '<div class="quality-top"><svg class="icon" aria-hidden="true"><use href="#' + item.icon + '"></use></svg><span>' + esc(item.label) + "</span></div>" +
        '<div class="quality-value ' + (item.cls === "bad" ? "negative" : (item.cls === "ok" ? "positive" : "")) + '">' + esc(item.value) + "</div>" +
        '<div class="quality-note">' + esc(item.note) + "</div>" +
        "</article>";
    }).join("");
    var rows = (quality.by_symbol || []).map(function (row) {
      return '<div class="quality-row"><span>' + esc(row.symbol) + "</span><span>" + row.gaps + " gaps, " + row.zero_volume + " zero volume, " + row.candles + " candles</span></div>";
    }).join("");
    var note = quality.note ? '<p class="quality-note-long">' + esc(quality.note) + "</p>" : "";
    byId("qualityDetail").innerHTML = rows || note
      ? '<div class="card quality">' + rows + note + "</div>"
      : "";
  }

  function renderFooter() {
    var meta = DATA.meta;
    byId("footerSource").textContent = "Source " + meta.source_db + " and local report JSON";
    byId("footerGenerated").textContent = "Generated " + fullTime(meta.generated_at) + ". Read only. No orders.";
  }

  function renderAllCharts() {
    destroyCharts();
    renderEquityChart();
    renderBreakdownCharts();
  }

  var chartState = {
    chart: null,
    series: null,
    canvas: null,
    overlays: null,
    symbol: null,
    timeframe: null,
    observer: null
  };
  var defaultVisibleBars = 180;

  function chartPalette() {
    return {
      text: css("--text"),
      muted: css("--muted"),
      border: css("--border"),
      grid: css("--border"),
      accent: css("--accent"),
      green: css("--green"),
      red: css("--red"),
      bg: css("--bg-elev")
    };
  }

  function hexToRgba(hex, alpha) {
    var value = String(hex || "").replace("#", "");
    if (value.length === 3) {
      value = value.split("").map(function (char) { return char + char; }).join("");
    }
    if (value.length !== 6) return "rgba(128,128,128," + alpha + ")";
    var red = parseInt(value.slice(0, 2), 16);
    var green = parseInt(value.slice(2, 4), 16);
    var blue = parseInt(value.slice(4, 6), 16);
    return "rgba(" + red + "," + green + "," + blue + "," + alpha + ")";
  }

  function pricePrecision(bars) {
    var last = bars.length ? bars[bars.length - 1].close : 1;
    if (last >= 1000) return 2;
    if (last >= 10) return 3;
    if (last >= 1) return 4;
    return 5;
  }

  function destroyCandlestick() {
    if (chartState.observer) {
      chartState.observer.disconnect();
      chartState.observer = null;
    }
    if (chartState.chart) {
      try { chartState.chart.remove(); } catch (error) {}
      chartState.chart = null;
    }
    chartState.series = null;
    chartState.canvas = null;
    chartState.overlays = null;
  }

  function chartSeries(payload, symbol, timeframe) {
    var bySymbol = payload.series && payload.series[symbol];
    return bySymbol ? bySymbol[timeframe] : null;
  }

  function chartScrollLeft(id) {
    var holder = byId(id);
    var strip = holder ? holder.querySelector(".chart-scroll") : null;
    return strip ? strip.scrollLeft : 0;
  }

  function restoreChartScroll(id, value) {
    var holder = byId(id);
    var strip = holder ? holder.querySelector(".chart-scroll") : null;
    if (strip) strip.scrollLeft = value;
  }

  function updateChartActiveStates() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-chart-symbol]"), function (button) {
      button.setAttribute("aria-pressed", button.getAttribute("data-chart-symbol") === chartState.symbol ? "true" : "false");
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-chart-timeframe]"), function (button) {
      button.setAttribute("aria-pressed", button.getAttribute("data-chart-timeframe") === chartState.timeframe ? "true" : "false");
    });
  }

  function renderChartControls(payload) {
    var symbols = payload.symbols || [];
    var timeframes = payload.timeframes || [];
    var symbolOffset = chartScrollLeft("chartSymbols");
    var timeframeOffset = chartScrollLeft("chartTimeframes");
    byId("chartSymbols").innerHTML =
      '<span class="chart-group-label">Symbol</span>' +
      '<span class="chart-scroll">' +
      symbols.map(function (symbol) {
        var active = symbol === chartState.symbol ? ' aria-pressed="true"' : ' aria-pressed="false"';
        return '<button type="button" class="chart-button" data-chart-symbol="' + esc(symbol) + '"' + active + ">" + esc(displaySymbol(symbol)) + "</button>";
      }).join("") + "</span>";
    byId("chartTimeframes").innerHTML =
      '<span class="chart-group-label">Timeframe</span>' +
      '<span class="chart-scroll">' +
      timeframes.map(function (timeframe) {
        var active = timeframe === chartState.timeframe ? ' aria-pressed="true"' : ' aria-pressed="false"';
        return '<button type="button" class="chart-button" data-chart-timeframe="' + esc(timeframe) + '"' + active + ">" + esc(timeframe) + "</button>";
      }).join("") + "</span>";
    restoreChartScroll("chartSymbols", symbolOffset);
    restoreChartScroll("chartTimeframes", timeframeOffset);
  }

  function syncChartControls(payload) {
    var holder = byId("chartSymbols");
    if (!holder || !holder.querySelector("[data-chart-symbol]")) {
      renderChartControls(payload);
      return;
    }
    updateChartActiveStates();
  }

  function setChartHint(text, isError) {
    var hint = byId("chartsHint");
    if (!hint) return;
    hint.textContent = text;
    hint.classList.toggle("error", !!isError);
  }

  function setChartLoading(loading) {
    var stage = byId("chartStage");
    if (!stage) return;
    stage.classList.toggle("is-loading", !!loading);
    if (loading) stage.setAttribute("aria-busy", "true");
    else stage.removeAttribute("aria-busy");
  }

  function showChartError(symbol, timeframe, error) {
    var message = String((error && (error.message || error)) || "Unknown error");
    setChartLoading(false);
    setChartHint("Could not load " + displaySymbol(symbol) + " " + timeframe + ": " + message, true);
    byId("chartLegend").innerHTML = '<span class="chip error">Chart load failed: ' + esc(message) + "</span>";
  }

  function seriesHasBars(payload, symbol, timeframe) {
    var data = chartSeries(payload, symbol, timeframe);
    return !!(data && data.bars && data.bars.length);
  }

  var candleRequestSeq = 0;
  var candleAbort = null;

  function loadCandles(symbol, timeframe, options) {
    options = options || {};
    var showLoading = options.loading !== false;
    var abortPrevious = options.abortPrevious !== false;
    var requestId = candleRequestSeq + 1;
    candleRequestSeq = requestId;
    if (abortPrevious && candleAbort) {
      try { candleAbort.abort(); } catch (error) {}
    }
    var controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    candleAbort = controller;
    if (showLoading) {
      setChartHint("Loading " + displaySymbol(symbol) + " " + timeframe + "...", false);
      setChartLoading(true);
    }
    var url = "/api/candles?symbol=" + encodeURIComponent(symbol) + "&tf=" + encodeURIComponent(timeframe);
    return fetchJson(url, controller ? controller.signal : null).then(function (payload) {
      if (requestId !== candleRequestSeq) return;
      if (candleAbort === controller) candleAbort = null;
      applyCandles(payload, symbol, timeframe);
    }).catch(function (error) {
      if (error && error.name === "AbortError") return;
      if (requestId !== candleRequestSeq) return;
      if (candleAbort === controller) candleAbort = null;
      showChartError(symbol, timeframe, error);
      setLiveStatus("Offline", error);
    });
  }

  function setChartSelection(payload, symbol, timeframe) {
    if (payload.symbols && payload.symbols.indexOf(symbol) >= 0) chartState.symbol = symbol;
    if (payload.timeframes && payload.timeframes.indexOf(timeframe) >= 0) chartState.timeframe = timeframe;
    syncChartControls(payload);
    if (seriesHasBars(payload, chartState.symbol, chartState.timeframe)) {
      renderCandlestick(payload);
    } else {
      loadCandles(chartState.symbol, chartState.timeframe);
    }
  }

  function chartLegend(payload, data) {
    var overlays = applyLayerFilter(data.overlays || {});
    var summary = data.summary || {};
    var boxes = overlays.boxes || [];
    var markers = overlays.markers || [];
    var segments = overlays.segments || [];
    var orderBlocks = boxes.filter(function (box) { return box.kind === "ORDER_BLOCK"; }).length;
    var fvgs = boxes.filter(function (box) { return box.kind === "FVG"; }).length;
    var swings = markers.filter(function (marker) { return marker.kind === "SWING"; }).length;
    var items = [
      { label: "Bars", value: plural((data.bars || []).length, "bar") },
      { label: "Range", value: barRange(data.bars || []) || "n/a" },
      { label: "Bias", value: summary.bias || "n/a" },
      { label: (summary.timeframe || chartState.timeframe || "Trend") + " trend", value: summary.trend || "n/a" },
      { label: "Setup", value: summary.setup || "n/a" },
      { label: "Order blocks", value: orderBlocks },
      { label: "Open FVG", value: fvgs },
      { label: "Structure lines", value: segments.length },
      { label: "Swings", value: swings }
    ];
    var errors = (payload.cache && payload.cache.errors) || [];
    byId("chartLegend").innerHTML = items.map(function (item) {
      return '<span class="chip"><span class="legend-swatch"></span>' + esc(item.label) + " " + esc(item.value) + "</span>";
    }).join("") + (errors.length
      ? '<span class="chip" title="' + esc(errors.join(" | ")) + '">Offline fallback used</span>'
      : "");
    var range = barRange(data.bars || []);
    byId("chartsHint").textContent = displaySymbol(chartState.symbol) + " " + chartState.timeframe + ", " +
      plural((data.bars || []).length, "bar") + (range ? ", " + range : "");
  }

  function drawChartOverlay() {
    var chart = chartState.chart;
    var series = chartState.series;
    var canvas = chartState.canvas;
    if (!chart || !series || !canvas) return;
    var stage = byId("chartStage");
    var width = Math.max(1, stage.clientWidth || 1);
    var height = Math.max(1, stage.clientHeight || 1);
    var ratio = window.devicePixelRatio || 1;
    var targetWidth = Math.round(width * ratio);
    var targetHeight = Math.round(height * ratio);
    if (canvas.width !== targetWidth || canvas.height !== targetHeight) {
      canvas.width = targetWidth;
      canvas.height = targetHeight;
    }
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";
    var context = canvas.getContext("2d");
    if (!context) return;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    var timeScale = chart.timeScale();
    var plotWidth = Math.max(40, Math.round(timeScale.width ? timeScale.width() : width - 70));
    var visible = timeScale.getVisibleRange ? timeScale.getVisibleRange() : null;
    function xFor(time) {
      var x = timeScale.timeToCoordinate(time);
      if (x === null || x === undefined) {
        if (visible) {
          if (time < visible.from) return 0;
          if (time > visible.to) return plotWidth;
        }
        return null;
      }
      return x;
    }
    function yFor(price) {
      var y = series.priceToCoordinate(price);
      return y === null || y === undefined ? null : y;
    }
    var overlays = chartState.overlays || {};
    (overlays.boxes || []).forEach(function (box) {
      var x1 = xFor(box.startTime);
      var x2 = xFor(box.endTime);
      if (x1 === null && x2 === null) return;
      if (x1 === null) x1 = 0;
      if (x2 === null) x2 = plotWidth;
      if (x2 < 0 || x1 > plotWidth) return;
      x1 = Math.max(0, Math.min(plotWidth, x1));
      x2 = Math.max(0, Math.min(plotWidth, x2));
      if (x2 < x1) {
        var swap = x1;
        x1 = x2;
        x2 = swap;
      }
      if (x2 - x1 < 1) x2 = x1 + 1;
      var y1 = yFor(box.high);
      var y2 = yFor(box.low);
      if (y1 === null || y2 === null) return;
      var top = Math.min(y1, y2);
      var bottom = Math.max(y1, y2);
      if (bottom < 0 || top > height) return;
      context.fillStyle = hexToRgba(box.color, box.emphasis ? 0.12 : 0.07);
      context.fillRect(x1, top, x2 - x1, Math.max(1, bottom - top));
      context.strokeStyle = hexToRgba(box.color, box.emphasis ? 0.85 : 0.5);
      context.lineWidth = box.emphasis ? 1.2 : 0.8;
      context.strokeRect(x1 + 0.5, top + 0.5, Math.max(1, x2 - x1 - 1), Math.max(1, bottom - top - 1));
      if (box.emphasis && bottom - top > 14 && x2 - x1 > 44) {
        context.fillStyle = hexToRgba(box.color, 0.95);
        context.font = "600 9px Inter, system-ui, sans-serif";
        context.fillText("OB", x1 + 5, top + 11);
      }
    });
    (overlays.segments || []).forEach(function (segment) {
      var x1 = xFor(segment.startTime);
      var x2 = xFor(segment.endTime);
      var y1 = yFor(segment.startPrice);
      var y2 = yFor(segment.endPrice);
      if (x1 === null || x2 === null || y1 === null || y2 === null) return;
      if ((x1 < 0 && x2 < 0) || (x1 > plotWidth && x2 > plotWidth)) return;
      context.strokeStyle = hexToRgba(segment.color, segment.emphasis ? 0.85 : 0.5);
      context.lineWidth = segment.emphasis ? 1.4 : 0.9;
      context.setLineDash([3, 4]);
      context.beginPath();
      context.moveTo(x1, y1);
      context.lineTo(x2, y2);
      context.stroke();
      context.setLineDash([]);
      if (segment.labelVisible && x2 - x1 > 40 && x2 > 0 && x2 < plotWidth) {
        context.fillStyle = hexToRgba(segment.color, 0.9);
        context.font = "600 9px Inter, system-ui, sans-serif";
        context.fillText(segment.label, Math.min(x2 + 4, plotWidth - 42), Math.max(11, y2 - 3));
      }
    });
  }

  function renderCandlestick(payload) {
    var data = chartSeries(payload, chartState.symbol, chartState.timeframe);
    setChartLoading(false);
    var hint = byId("chartsHint");
    if (hint) hint.classList.remove("error");
    setLayerTimeframe(chartState.timeframe);
    var stage = byId("chartStage");
    destroyCandlestick();
    stage.innerHTML = "";
    if (typeof LightweightCharts === "undefined") {
      stage.innerHTML = chartEmptyHtml("Chart library unavailable", "The vendored chart library did not load. Reload the page or regenerate the dashboard.");
      byId("chartLegend").innerHTML = "";
      return;
    }
    if (!data || !data.bars || !data.bars.length) {
      stage.innerHTML = chartEmptyHtml(
        "No closed candles for " + displaySymbol(chartState.symbol) + " " + chartState.timeframe,
        "Regenerate with a live Deriv connection to populate the candle cache."
      );
      byId("chartsHint").textContent = displaySymbol(chartState.symbol) + " " + chartState.timeframe + ", no candles";
      byId("chartLegend").innerHTML = "";
      return;
    }
    var palette = chartPalette();
    var precision = pricePrecision(data.bars);
    var chart = LightweightCharts.createChart(stage, {
      width: stage.clientWidth || 640,
      height: stage.clientHeight || 380,
      layout: {
        background: { type: "solid", color: palette.bg },
        textColor: palette.text,
        fontFamily: "Inter, ui-sans-serif, system-ui, sans-serif"
      },
      grid: {
        vertLines: { color: palette.grid },
        horzLines: { color: palette.grid }
      },
      rightPriceScale: { borderColor: palette.border },
      timeScale: {
        borderColor: palette.border,
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 5
      },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      localization: {
        priceFormatter: function (price) { return Number(price).toFixed(precision); }
      }
    });
    var series = chart.addCandlestickSeries({
      upColor: palette.green,
      downColor: palette.red,
      borderUpColor: palette.green,
      borderDownColor: palette.red,
      wickUpColor: palette.green,
      wickDownColor: palette.red,
      priceLineVisible: false,
      lastValueVisible: true,
      priceFormat: {
        type: "price",
        precision: precision,
        minMove: Math.pow(10, -precision)
      }
    });
    series.setData(data.bars);
    var overlays = applyLayerFilter(data.overlays || {});
    var markers = (overlays.markers || [])
      .filter(function (marker) { return marker && marker.time != null; })
      .sort(function (left, right) { return left.time - right.time; })
      .map(function (marker) {
        return {
          time: marker.time,
          position: marker.position || "aboveBar",
          shape: marker.shape || "circle",
          color: marker.color || palette.muted,
          text: marker.text || "",
          size: 1
        };
      });
    if (markers.length) series.setMarkers(markers);
    (overlays.priceLines || []).forEach(function (line) {
      if (line == null || line.price == null) return;
      series.createPriceLine({
        price: Number(line.price),
        color: line.color || palette.accent,
        lineWidth: 1,
        lineStyle: Number(line.lineStyle) || 0,
        axisLabelVisible: true,
        title: line.title || ""
      });
    });
    var canvas = document.createElement("canvas");
    canvas.className = "chart-overlay";
    stage.appendChild(canvas);
    chartState.chart = chart;
    chartState.series = series;
    chartState.canvas = canvas;
    chartState.overlays = overlays;
    var redraw = function () { drawChartOverlay(); };
    if (chart.timeScale().subscribeVisibleLogicalRangeChange) {
      chart.timeScale().subscribeVisibleLogicalRangeChange(redraw);
    }
    if (chart.timeScale().subscribeVisibleTimeRangeChange) {
      chart.timeScale().subscribeVisibleTimeRangeChange(redraw);
    }
    if (window.ResizeObserver) {
      chartState.observer = new ResizeObserver(function () {
        chart.applyOptions({ width: stage.clientWidth || 640, height: stage.clientHeight || 380 });
        drawChartOverlay();
      });
      chartState.observer.observe(stage);
    }
    var bars = data.bars;
    var visibleBars = Math.min(defaultVisibleBars, bars.length);
    if (bars.length > visibleBars) {
      chart.timeScale().setVisibleLogicalRange({ from: bars.length - visibleBars, to: bars.length + 2 });
    } else {
      chart.timeScale().fitContent();
    }
    chartLegend(payload, data);
    setTimeout(drawChartOverlay, 0);
  }

  function renderCharts() {
    var payload = DATA.charts;
    var stage = byId("chartStage");
    if (!payload || !payload.symbols || !payload.symbols.length) {
      destroyCandlestick();
      stage.innerHTML = chartEmptyHtml(
        "No chart data",
        "Run the generator with a live Deriv connection to fetch candles."
      );
      byId("chartsHint").textContent = "No candle data";
      byId("chartLegend").innerHTML = "";
      return;
    }
    var defaults = payload.default || {};
    if (!chartState.symbol || payload.symbols.indexOf(chartState.symbol) < 0) {
      chartState.symbol = defaults.symbol || payload.symbols[0];
    }
    if (!chartState.timeframe || payload.timeframes.indexOf(chartState.timeframe) < 0) {
      chartState.timeframe = defaults.timeframe || payload.timeframes[0];
    }
    renderChartControls(payload);
    renderCandlestick(payload);
  }

  function bindChartControls() {
    byId("chartSymbols").addEventListener("click", function (event) {
      var button = event.target.closest("[data-chart-symbol]");
      if (!button || !DATA.charts) return;
      setChartSelection(DATA.charts, button.getAttribute("data-chart-symbol"), chartState.timeframe);
    });
    byId("chartTimeframes").addEventListener("click", function (event) {
      var button = event.target.closest("[data-chart-timeframe]");
      if (!button || !DATA.charts) return;
      setChartSelection(DATA.charts, chartState.symbol, button.getAttribute("data-chart-timeframe"));
    });
  }

  function fetchJson(url, signal) {
    var options = { cache: "no-store", headers: { Accept: "application/json" } };
    if (signal) options.signal = signal;
    return fetch(url, options).then(function (response) {
      if (!response.ok) throw new Error(url + " returned " + response.status);
      return response.json();
    });
  }

  function setLiveStatus(text, error) {
    var chip = byId("liveChip");
    var label = byId("liveChipText");
    if (label) label.textContent = text;
    if (!chip) return;
    chip.classList.toggle("stale", !!error);
    chip.title = error ? String(error.message || error) : "Live data refreshed from the server";
  }

  function mergeOverview(payload) {
    if (!payload) return;
    DATA.meta = payload.meta || DATA.meta;
    DATA.kpis = payload.kpis || DATA.kpis;
    DATA.equity = payload.equity || DATA.equity;
    DATA.breakdowns = payload.breakdowns || DATA.breakdowns;
    if ("quality" in payload) DATA.quality = payload.quality;
  }

  function mergeCalendar(payload) {
    if (!payload) return;
    DATA.context = DATA.context || {};
    if (payload.news) DATA.context.news = payload.news;
    if (payload.major_events) DATA.context.major_events = payload.major_events;
    if ("next_major" in payload) DATA.context.next_major = payload.next_major;
    if (payload.notes) DATA.context.notes = payload.notes;
  }

  function mergeHeatmap(payload) {
    if (!payload) return;
    DATA.context = DATA.context || {};
    if ("heatmap" in payload) DATA.context.heatmap = payload.heatmap;
    if (payload.notes) DATA.context.notes = payload.notes;
  }

  function mergeEvidence(payload) {
    if (payload) DATA.evidence = payload;
  }

  function applyCandles(payload, symbol, timeframe) {
    if (!payload) return;
    if (!DATA.charts) DATA.charts = { symbols: [], timeframes: [], series: {}, default: {} };
    var charts = DATA.charts;
    charts.symbols = charts.symbols || [];
    charts.timeframes = charts.timeframes || [];
    charts.series = charts.series || {};
    if (!charts.symbols.length) charts.symbols = [symbol];
    if (charts.symbols.indexOf(symbol) < 0) charts.symbols.push(symbol);
    if (!charts.timeframes.length) charts.timeframes = [timeframe];
    if (charts.timeframes.indexOf(timeframe) < 0) charts.timeframes.push(timeframe);
    charts.series[symbol] = charts.series[symbol] || {};
    charts.series[symbol][timeframe] = {
      symbol: symbol,
      timeframe: timeframe,
      bars: payload.bars || [],
      overlays: payload.overlays || {},
      summary: payload.summary || {}
    };
    if (payload.layers) charts.layers = payload.layers;
    charts.default = charts.default || { symbol: symbol, timeframe: timeframe };
    chartState.symbol = symbol;
    chartState.timeframe = timeframe;
    syncChartControls(charts);
    renderCandlestick(charts);
    if (payload.live && payload.live.generated_at) {
      setLiveStatus("Live " + new Date(payload.live.generated_at).toLocaleTimeString(), payload.live.error ? new Error(payload.live.error) : null);
    }
  }

  function refreshLive() {
    var failures = 0;
    var jobs = [
      fetchJson("/api/overview").then(mergeOverview),
      fetchJson("/api/trades").then(function (payload) {
        if (payload && payload.trades) DATA.trades = payload.trades;
      }),
      fetchJson("/api/setups").then(function (payload) {
        if (!payload) return;
        if (payload.rejected) DATA.rejected = payload.rejected;
        if (payload.missed) DATA.missed = payload.missed;
        if (payload.breakdowns && payload.breakdowns.setup) DATA.breakdowns.setup = payload.breakdowns.setup;
      }),
      fetchJson("/api/tcr_backtest").then(function (payload) {
        if (payload) DATA.tcr = payload;
      }),
      fetchJson("/api/evidence").then(mergeEvidence),
      fetchJson("/api/calendar").then(mergeCalendar),
      fetchJson("/api/heatmap").then(mergeHeatmap)
    ];
    Promise.allSettled(jobs).then(function (results) {
      results.forEach(function (result) {
        if (result.status === "rejected") failures += 1;
      });
      renderHeader();
      renderMajorEvents();
      renderKpis();
      renderEvidence();
      renderTcr();
      renderCalendar();
      renderHeatmap();
      renderTrades();
      renderBreakdownShell();
      renderRejected();
      renderMissed();
      renderQuality();
      renderAllCharts();
      var defaults = (DATA.charts && DATA.charts.default) || {};
      var symbol = chartState.symbol || defaults.symbol || "EUR/USD";
      var timeframe = chartState.timeframe || defaults.timeframe || "M15";
      return loadCandles(symbol, timeframe, {
        loading: !chartState.chart,
        abortPrevious: false
      }).then(function () { return failures; });
    }).then(function (count) {
      var stamp = new Date().toLocaleTimeString();
      setLiveStatus(count ? "Partial " + stamp : "Live " + stamp, count ? new Error("Some live sources were unavailable") : null);
    }).catch(function (error) {
      setLiveStatus("Offline", error);
    });
  }

  function startLiveRefresh() {
    if (liveTimer) clearInterval(liveTimer);
    var seconds = Number((DATA.meta && DATA.meta.live_refresh_seconds) || 45);
    if (!isFinite(seconds) || seconds < 30) seconds = 45;
    liveTimer = setInterval(refreshLive, Math.max(30, seconds) * 1000);
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") refreshLive();
    });
  }

  function initPanels() {
    var stored = readStored("aeigis-panels", {}) || {};
    var panels = Array.prototype.slice.call(document.querySelectorAll("[data-collapsible]"));
    panels.forEach(function (panel) {
      var id = panel.id || panel.getAttribute("data-collapsible");
      var button = panel.querySelector(".collapse-toggle");
      var hasStored = Object.prototype.hasOwnProperty.call(stored, id);
      var collapsed = hasStored ? stored[id] === true : panel.getAttribute("data-collapsed-default") === "true";
      panel.classList.toggle("collapsed", collapsed);
      if (!button) return;
      button.setAttribute("aria-expanded", collapsed ? "false" : "true");
      function togglePanel() {
        var next = !panel.classList.contains("collapsed");
        panel.classList.toggle("collapsed", next);
        button.setAttribute("aria-expanded", next ? "false" : "true");
        var state = readStored("aeigis-panels", {}) || {};
        state[id] = next;
        writeStored("aeigis-panels", state);
        if (!next) {
          setTimeout(function () { renderAllCharts(); renderCharts(); renderTcr(); renderEvidence(); }, 0);
        }
      }
      button.addEventListener("click", function (ev) { ev.stopPropagation(); togglePanel(); });
      var head = panel.querySelector(".section-head");
      if (head) {
        head.addEventListener("click", function (ev) {
          if (ev.target.closest(".collapse-toggle")) return;
          togglePanel();
        });
      }
    });
  }

  function initSidebar() {
    var links = Array.prototype.slice.call(document.querySelectorAll(".nav-link"));
    function activate(hash) {
      links.forEach(function (link) {
        link.classList.toggle("active", link.getAttribute("href") === hash);
      });
    }
    var sections = links.map(function (link) {
      return document.querySelector(link.getAttribute("href"));
    }).filter(Boolean);
    if ("IntersectionObserver" in window) {
      var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) activate("#" + entry.target.id);
        });
      }, { rootMargin: "-25% 0px -65% 0px", threshold: 0 });
      sections.forEach(function (section) { observer.observe(section); });
    }
    links.forEach(function (link) {
      link.addEventListener("click", function () {
        activate(link.getAttribute("href"));
      });
    });
    if (links.length) activate(links[0].getAttribute("href"));
  }

  function syncThemeButton() {
    var dark = root.dataset.theme !== "light";
    var button = byId("themeToggle");
    button.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
    button.setAttribute("title", dark ? "Switch to light theme" : "Switch to dark theme");
  }

  function init() {
    renderHeader();
    renderMajorEvents();
    renderKpis();
    renderEvidence();
    renderTcr();
    renderCalendar();
    renderHeatmap();
    renderTrades();
    renderBreakdownShell();
    renderRejected();
    renderMissed();
    renderQuality();
    renderFooter();
    renderAllCharts();
    renderCharts();
    bindChartControls();
    renderLayerControls();
    bindLayerControls();
    initPanels();
    initSidebar();
    syncThemeButton();
    if (window.location.protocol !== "file:") {
      startLiveRefresh();
      refreshLive();
    } else {
      setLiveStatus("Read only");
    }
    byId("themeToggle").addEventListener("click", function () {
      var next = root.dataset.theme === "light" ? "dark" : "light";
      root.dataset.theme = next;
      try { localStorage.setItem("aeigis-theme", next); } catch (error) {}
      syncThemeButton();
      renderAllCharts();
      renderCharts();
      renderTcr();
    });
  }

  init();
})();
</script>
</body>
</html>
"""


_ASSET_DIR = Path(__file__).resolve().parent / "assets"
_LWC_ASSET = _ASSET_DIR / "lightweight-charts.standalone.production.js"
_LWC_CACHE: str | None = None
_CHARTJS_ASSET = _ASSET_DIR / "chart.umd.min.js"
_CHARTJS_CACHE: str | None = None


def _lightweight_charts_js() -> str:
    global _LWC_CACHE
    if _LWC_CACHE is None:
        _LWC_CACHE = _LWC_ASSET.read_text(encoding="utf-8")
    return _LWC_CACHE


def _chartjs_js() -> str:
    """Vendored Chart.js.

    Inlined rather than loaded from a CDN: the dashboard must render on a plain
    phone connection, and one blocked third party request used to leave every
    Chart.js panel empty.
    """
    global _CHARTJS_CACHE
    if _CHARTJS_CACHE is None:
        _CHARTJS_CACHE = _CHARTJS_ASSET.read_text(encoding="utf-8")
    return _CHARTJS_CACHE


def render_dashboard(data: dict[str, Any]) -> str:
    """Render a complete HTML document with the payload embedded as JSON."""
    payload = json.dumps(
        data,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).replace("</", "<\\/")
    return (
        _HTML.replace("__DATA_JSON__", payload)
        .replace("__LWC_JS__", _lightweight_charts_js())
        .replace("__CHARTJS_JS__", _chartjs_js())
    )


def generate_dashboard(
    data: dict[str, Any],
    out: str | Path = "dashboard.html",
) -> Path:
    """Write the dashboard HTML and return the output path."""
    path = Path(out).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_dashboard(data), encoding="utf-8")
    return path
