// A page as the coder model writes one for `offer_page` (services/main/tools/page.py): hello's messages as a
// calendar, each day shaded by how many there were. It reads everything from `DATA` and uses only the variables
// the frame sets (lib/page.ts), so it is also what a page is expected to look like.

/** hello's messages by day, the five weeks up to today: what the request behind the page answers now. */
export function mockCalendarData(today: Date): { days: { day: string; count: number }[]; total: number } {
  const days = Array.from({ length: 35 }, (_, i) => {
    const d = new Date(today);
    d.setDate(d.getDate() - (34 - i));
    const n = (i * 7 + 3) % 11; // steady numbers: a test reads them
    const count = d.getDay() === 0 ? 0 : n > 8 ? n * 3 : n;
    return { day: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`, count };
  });
  return { days, total: days.reduce((sum, d) => sum + d.count, 0) };
}

export const MOCK_CALENDAR_HTML = `<style>
  .top { display: flex; align-items: baseline; gap: 10px; margin-bottom: 16px; flex-wrap: wrap; }
  .big { font-size: 28px; font-weight: 600; letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }
  .sub { color: var(--ink3); font-size: 13px; }
  .grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
  .dow { font-size: 11px; color: var(--ink3); text-align: center; padding-bottom: 2px; }
  .cell { position: relative; aspect-ratio: 1; min-height: 40px; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
  .fill { position: absolute; inset: 0; background: var(--accent); }
  .cell span { position: absolute; left: 7px; font-size: 11px; font-variant-numeric: tabular-nums; }
  .d { top: 5px; color: var(--ink3); }
  .n { bottom: 5px; color: var(--ink); font-weight: 600; font-size: 13px; }
  .gap { visibility: hidden; }
  h2 { margin: 22px 0 8px; font-size: 12px; font-weight: 500; color: var(--ink3); }
  .row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-top: 1px solid var(--line); font-size: 13.5px; }
  .row b { font-weight: 600; font-variant-numeric: tabular-nums; }
  .none { color: var(--ink3); }
</style>
<div class="top"><span class="big" id="total"></span><span class="sub" id="span"></span></div>
<div class="grid" id="grid"></div>
<h2>Busiest days</h2>
<div id="top"></div>
<script>
  (function () {
    var days = (DATA && DATA.days) || [];
    var el = function (tag, cls, text) {
      var e = document.createElement(tag);
      if (cls) e.className = cls;
      if (text != null) e.textContent = text;
      return e;
    };
    var at = function (iso) { return new Date(iso + "T00:00:00"); };
    var grid = document.getElementById("grid"), top = document.getElementById("top");
    if (!days.length) {
      grid.replaceWith(el("p", "none", "Nothing yet."));
      return;
    }
    var max = Math.max.apply(null, days.map(function (d) { return d.count; })) || 1;
    document.getElementById("total").textContent = Number(DATA.total || 0).toLocaleString();
    document.getElementById("span").textContent = "messages in " + days.length + " days";
    ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].forEach(function (d) { grid.appendChild(el("div", "dow", d)); });
    for (var i = 0, lead = (at(days[0].day).getDay() + 6) % 7; i < lead; i++) grid.appendChild(el("div", "cell gap"));
    days.forEach(function (d) {
      var cell = el("div", "cell"), fill = el("div", "fill");
      fill.style.opacity = d.count ? 0.08 + 0.5 * (d.count / max) : 0;
      cell.title = at(d.day).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }) + ": " + d.count;
      cell.appendChild(fill);
      cell.appendChild(el("span", "d", at(d.day).getDate()));
      if (d.count) cell.appendChild(el("span", "n", d.count.toLocaleString()));
      grid.appendChild(cell);
    });
    days.slice().sort(function (a, b) { return b.count - a.count; }).slice(0, 3).forEach(function (d) {
      var row = el("div", "row");
      row.appendChild(el("span", "", at(d.day).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" })));
      row.appendChild(el("b", "", d.count.toLocaleString()));
      top.appendChild(row);
    });
  })();
</script>`;
