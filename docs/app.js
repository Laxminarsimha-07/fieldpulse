"use strict";

const STATUS = {
  healthy:  { icon: "✓", colour: "#0ca30c", text: "Healthy" },
  watch:    { icon: "!", colour: "#fab219", text: "Watch" },
  stressed: { icon: "✕", colour: "#d03b3b", text: "Stressed" },
  none:     { icon: "–", colour: "#8b94a6", text: "Not judged" },
};
const DAY = 86400000;
const STALE_DAYS = 25;   // an older reading no longer describes the field

const $ = (id) => document.getElementById(id);
const time = (iso) => Date.parse(iso + "T00:00:00Z");
const pretty = (iso) => new Date(time(iso)).toLocaleDateString("en-IN",
  { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

// Field names come from a file anyone can edit, so never insert them as HTML.
const safe = (value) => String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

let data, dates, day, selected, shapes = {};

// The newest clear reading on or before the chosen day.
function readingOn(field) {
  const reading = field.readings.filter((r) => r.date <= day).at(-1);
  if (!reading) return null;
  return (time(day) - time(reading.date)) / DAY > STALE_DAYS ? null : reading;
}

function statusOf(field) {
  const reading = readingOn(field);
  return reading && STATUS[reading.status] ? reading.status : "none";
}

function mark(status) {
  return `<span class="mark ${status}" aria-hidden="true">${STATUS[status].icon}</span>`;
}

function drawMap() {
  const map = L.map("map");
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    { maxZoom: 18, attribution: "Imagery © Esri and its data partners" }).addTo(map);
  const all = L.featureGroup().addTo(map);
  for (const field of data.fields) {
    shapes[field.id] = L.geoJSON(field.geometry)
      .bindTooltip(safe(field.name))
      .on("click", () => select(field.id))
      .addTo(all);
  }
  map.fitBounds(all.getBounds(), { padding: [40, 40] });
}

function render() {
  $("day-text").textContent = pretty(day);
  $("day").setAttribute("aria-valuetext", pretty(day));
  const count = { healthy: 0, watch: 0, stressed: 0, none: 0 };

  $("list").innerHTML = data.fields.map((field) => {
    const status = statusOf(field), reading = readingOn(field);
    count[status]++;
    shapes[field.id].setStyle({
      color: field.id === selected ? "#ffffff" : STATUS[status].colour,
      weight: field.id === selected ? 4 : 2,
      fillColor: STATUS[status].colour, fillOpacity: 0.55,
    });
    return `<button class="field" data-id="${field.id}" aria-pressed="${field.id === selected}">
      ${mark(status)}
      <span><b>${safe(field.name)}</b><br><small>${safe(field.crop)}, ${field.area_ha} ha</small></span>
      <span>${STATUS[status].text}<br><small>${reading ? "NDVI " + reading.ndvi.toFixed(2) : "no recent image"}</small></span>
    </button>`;
  }).join("");
  $("summary").textContent = `${data.fields.length} fields: ${count.stressed} stressed, ` +
    `${count.watch} to watch, ${count.healthy} healthy, ${count.none} not judged`;
  renderDetail();
}

function renderDetail() {
  const field = data.fields.find((f) => f.id === selected);
  const reading = readingOn(field);
  let story;
  if (!reading) {
    story = `<p>No clear satellite image in the ${STALE_DAYS} days before this date.</p>`;
  } else if (reading.reasons.length) {
    story = `<ul>${reading.reasons.map((r) => `<li>${safe(r)}</li>`).join("")}</ul>`;
  } else if (reading.status === "healthy") {
    story = "<p>All three stress checks passed.</p>";
  } else {
    story = `<p>Crop stage: ${safe(reading.stage)}. Stress is only judged while the crop is growing.</p>`;
  }

  $("detail").innerHTML = `
    <h2>${safe(field.name)}</h2>
    <p class="soft">Sown ${pretty(field.sown_on)}, ${field.duration_days}-day crop${
      reading ? `. Last clear image ${pretty(reading.date)}` : ""}</p>
    ${story}
    <h3>Greenness (NDVI)</h3>
    <div class="key"><span><i></i>This field</span><span><i class="others"></i>Similar fields</span></div>
    <div class="chart" id="ndvi"></div>
    <h3>Leaf water (LSWI)</h3>
    <div class="chart" id="lswi"></div>
    <details><summary>All readings</summary><table>
      <tr><th>Date</th><th>NDVI</th><th>LSWI</th><th>Stage</th><th>Status</th></tr>
      ${field.readings.map((r) => `<tr><td>${pretty(r.date)}</td><td>${r.ndvi.toFixed(2)}</td>
        <td>${r.lswi.toFixed(2)}</td><td>${safe(r.stage)}</td><td>${safe(r.status)}</td></tr>`).join("")}
    </table></details>`;

  if (field.readings.length) {
    drawChart($("ndvi"), field, "ndvi", 0, 1);
    drawChart($("lswi"), field, "lswi", -0.5, 0.75);
  }
}

function drawChart(box, field, key, low, high) {
  const W = 400, H = 150, left = 34, right = 8, top = 10, bottom = 22;
  const rows = field.readings;
  const t0 = time(data.start), t1 = time(data.end);
  low = Math.min(low, ...rows.map((r) => r[key]));
  const x = (iso) => left + (W - left - right) * (time(iso) - t0) / (t1 - t0);
  const y = (v) => H - bottom - (H - top - bottom) * (v - low) / (high - low);
  const line = (list, k) => list.map((r, i) => `${i ? "L" : "M"}${x(r.date).toFixed(1)} ${y(r[k]).toFixed(1)}`).join("");

  const ticks = (key === "ndvi" ? [0, 0.5, 1] : [-0.5, 0, 0.5]).map((v) =>
    `<line x1="${left}" x2="${W - right}" y1="${y(v)}" y2="${y(v)}" stroke="#d5dbe6"/>
     <text x="${left - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join("");

  // One label per month, thinned out when the period is long.
  const months = [], first = new Date(t0);
  for (let m = 1; ; m++) {
    const at = Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + m, 1);
    if (at > t1) break;
    months.push(new Date(at).toISOString().slice(0, 10));
  }
  const every = Math.ceil(months.length / 6);
  const labels = months.filter((_, i) => i % every === 0).map((iso) =>
    `<text x="${x(iso)}" y="${H - 5}" text-anchor="middle">${
      new Date(time(iso)).toLocaleDateString("en-IN", { month: "short", timeZone: "UTC" })}</text>`).join("");

  const others = rows.filter((r) => r.neighbours !== null);
  const dots = rows.filter((r) => r.status === "watch" || r.status === "stressed").map((r) =>
    `<circle cx="${x(r.date)}" cy="${y(r[key])}" r="4.5" fill="${STATUS[r.status].colour}" stroke="#fff" stroke-width="2"/>`).join("");

  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${key.toUpperCase()} over time. Values are in the All readings table.">
    ${ticks}${labels}
    <line x1="${x(day)}" x2="${x(day)}" y1="${top}" y2="${H - bottom}" stroke="#1b2740" stroke-dasharray="2 3"/>
    ${key === "ndvi" ? `<path d="${line(others, "neighbours")}" fill="none" stroke="#8b94a6" stroke-width="2" stroke-dasharray="5 4"/>` : ""}
    <path d="${line(rows, key)}" fill="none" stroke="#224a8f" stroke-width="2" stroke-linejoin="round"/>
    ${dots}<circle class="here" r="4.5" fill="#224a8f" stroke="#fff" stroke-width="2" visibility="hidden"/>
  </svg><div class="tip" hidden></div>`;

  const svg = box.querySelector("svg"), here = box.querySelector(".here"), tip = box.querySelector(".tip");
  svg.addEventListener("pointermove", (event) => {
    const frame = svg.getBoundingClientRect();
    const px = (event.clientX - frame.left) * W / frame.width;
    const near = rows.reduce((a, b) => Math.abs(x(b.date) - px) < Math.abs(x(a.date) - px) ? b : a);
    here.setAttribute("cx", x(near.date));
    here.setAttribute("cy", y(near[key]));
    here.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.textContent = `${pretty(near.date)}: ${near[key].toFixed(2)}`;
    const at = x(near.date) * frame.width / W - tip.offsetWidth / 2;
    tip.style.left = `${Math.max(0, Math.min(frame.width - tip.offsetWidth, at))}px`;
  });
  svg.addEventListener("pointerleave", () => {
    here.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
}

function select(id) {
  selected = id;
  render();
}

async function start() {
  try {
    const reply = await fetch("data/results.json");
    if (!reply.ok) throw new Error();
    data = await reply.json();
  } catch {
    $("summary").textContent = "No results found. Run “python -m fieldpulse demo”, " +
      "then open this page through “python -m http.server --directory docs”.";
    return;
  }
  $("demo").hidden = !data.demo;
  dates = [...new Set(data.fields.flatMap((f) => f.readings.map((r) => r.date)))].sort();
  day = dates.at(-1);
  $("day").max = dates.length - 1;

  // Open on the newest day with the most serious problem, if there is one.
  const worst = data.fields.flatMap((f) => f.readings.map((r) => ({ id: f.id, ...r })))
    .filter((r) => r.status === "stressed" || r.status === "watch")
    .sort((a, b) => (a.status === "stressed") - (b.status === "stressed") || a.date.localeCompare(b.date)).at(-1);
  if (worst) day = worst.date;
  selected = worst ? worst.id : data.fields[0].id;
  $("day").value = dates.indexOf(day);

  drawMap();
  render();
  $("day").addEventListener("input", (event) => { day = dates[event.target.value]; render(); });
  $("list").addEventListener("click", (event) => {
    const button = event.target.closest(".field");
    if (!button) return;
    select(button.dataset.id);
    $("list").querySelector(`[data-id="${selected}"]`).focus();
  });
}

start();
