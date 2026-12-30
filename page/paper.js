// st.html cannot send clicks or animate a change, so the summary and the lists come through here
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

// what the page showed before this draw
const numbers = {};
const bars = {};
const lists = {};

const formats = {
  usd: (v) => "$" + (v / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  percent: (v) => (v * 100).toFixed(1) + "%",
  count: (v) => String(Math.round(v)),
};

function roll(number) {
  const { roll: key, value, as } = number.dataset;
  const from = numbers[key] ?? 0;
  const to = Number(value);
  const final = number.textContent;
  numbers[key] = to;
  if (from === to) number.classList.add("same");
  if (calm || from === to) return;
  const start = performance.now();
  const step = (now) => {
    const t = Math.min(1, Math.max(0, now - start) / 800);
    number.textContent = t < 1 ? formats[as](from + (to - from) * (1 - (1 - t) ** 3)) : final;
    if (t < 1) requestAnimationFrame(step);
  };
  step(start);
}

function grow(bar) {
  const width = bar.style.width;
  bar.style.width = bars[bar.dataset.bar] ?? "0%";
  bar.getBoundingClientRect(); // the browser has to see the old width first
  bar.style.width = bars[bar.dataset.bar] = width;
}

// only rows that were not on the paper before get printed
function print(paper, list) {
  const rows = [...paper.querySelectorAll("tbody tr")];
  const old = lists[list] ?? [];
  const added = rows.filter((row) => !old.includes(row.dataset.row));
  added.forEach((row, n) => {
    row.classList.add("printing");
    row.classList.toggle("added", added.length < rows.length);
    row.style.setProperty("--wait", Math.min(n, 12) * 40 + "ms");
  });
  lists[list] = rows.map((row) => row.dataset.row);
  return String(old) === String(lists[list]);
}

export default function ({ data, parentElement: root, setTriggerValue }) {
  const open = (id) => {
    for (const row of root.querySelectorAll("tr[data-row]")) row.classList.toggle("open", row.dataset.row === id);
  };

  if (root.drawn !== data.html) {
    const scrolled = root.querySelector(".printout")?.scrollTop;
    root.drawn = data.html;
    root.innerHTML = data.html;
    root.querySelectorAll("[data-roll]").forEach(roll);
    root.querySelectorAll("[data-bar]").forEach(grow);
    const paper = root.querySelector(".printout");
    if (paper && print(paper, data.list)) paper.scrollTop = scrolled ?? 0;
  }
  open(data.open);

  root.onclick = (event) => {
    const button = event.target.closest("tr")?.querySelector("[data-pick]");
    if (!button) return;
    open(button.dataset.pick);
    setTriggerValue("picked", button.dataset.pick);
  };
}
