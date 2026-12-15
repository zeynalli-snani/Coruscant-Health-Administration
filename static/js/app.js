(function () {
  "use strict";

  const SVG = "http://www.w3.org/2000/svg";
  const METRICS = {
    heart_rate: { label: "Heart rate", unit: "bpm" },
    systolic: { label: "Systolic", unit: "mmHg" },
    diastolic: { label: "Diastolic", unit: "mmHg" },
    glucose: { label: "Glucose", unit: "mg/dL" },
    spo2: { label: "SpO2", unit: "%" },
    temperature: { label: "Temperature", unit: "°C" },
  };

  function el(name, attrs, parent) {
    const node = document.createElementNS(SVG, name);
    Object.entries(attrs || {}).forEach(([key, value]) => node.setAttribute(key, value));
    if (parent) parent.appendChild(node);
    return node;
  }

  function niceStep(span) {
    const raw = span / 4;
    const power = Math.pow(10, Math.floor(Math.log10(raw)));
    const scaled = raw / power;
    return (scaled < 1.5 ? 1 : scaled < 3 ? 2 : scaled < 7 ? 5 : 10) * power;
  }

  function formatDay(date) {
    return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }

  function formatStamp(date) {
    return date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function drawChart(root, data, metric, days) {
    const svg = root.querySelector("svg.chart");
    const tip = root.querySelector(".chart-tip");
    const empty = root.querySelector("[data-chart-empty]");
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    tip.hidden = true;

    const cutoff = Date.now() - days * 86400000;
    const points = data.labels
      .map((label, index) => ({ t: new Date(label), v: data[metric][index] }))
      .filter((point) => point.v !== null && point.t.getTime() >= cutoff);

    if (points.length === 0) {
      svg.hidden = true;
      empty.hidden = false;
      return;
    }
    svg.hidden = false;
    empty.hidden = true;

    const width = svg.clientWidth || 640;
    const height = 260;
    const pad = { top: 14, right: 14, bottom: 28, left: 44 };
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);

    const [low, high] = data.ranges[metric];
    const values = points.map((p) => p.v).concat([low, high]);
    let min = Math.min(...values);
    let max = Math.max(...values);
    const margin = (max - min) * 0.12 || 1;
    min -= margin;
    max += margin;
    const step = niceStep(max - min);
    min = Math.floor(min / step) * step;
    max = Math.ceil(max / step) * step;

    const t0 = Math.min(cutoff, points[0].t.getTime());
    const t1 = Math.max(Date.now(), points[points.length - 1].t.getTime());
    const x = (t) => pad.left + ((t - t0) / (t1 - t0 || 1)) * (width - pad.left - pad.right);
    const y = (v) => pad.top + (1 - (v - min) / (max - min)) * (height - pad.top - pad.bottom);

    el("rect", { class: "band", x: pad.left, width: width - pad.left - pad.right, y: y(high), height: Math.max(0, y(low) - y(high)) }, svg);

    for (let v = min; v <= max + step / 2; v += step) {
      el("line", { class: "grid-line", x1: pad.left, x2: width - pad.right, y1: y(v), y2: y(v) }, svg);
      const text = el("text", { x: pad.left - 8, y: y(v) + 4, "text-anchor": "end" }, svg);
      text.textContent = Number.isInteger(step) ? Math.round(v) : v.toFixed(1);
    }

    const ticks = Math.min(6, Math.max(2, Math.floor((width - pad.left) / 110)));
    for (let i = 0; i <= ticks; i += 1) {
      const t = t0 + ((t1 - t0) * i) / ticks;
      const text = el("text", { x: x(t), y: height - 8, "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle" }, svg);
      text.textContent = formatDay(new Date(t));
    }

    const path = points.map((p, i) => `${i ? "L" : "M"}${x(p.t.getTime()).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
    el("path", { class: "line", d: path }, svg);

    const showDots = points.length <= 120;
    points.forEach((p) => {
      const out = p.v < low || p.v > high;
      if (showDots || out) {
        el("circle", { class: out ? "dot out" : "dot", cx: x(p.t.getTime()), cy: y(p.v), r: out ? 3.2 : 2.6 }, svg);
      }
    });

    const info = METRICS[metric];
    const overlay = el("rect", { x: pad.left, y: pad.top, width: width - pad.left - pad.right, height: height - pad.top - pad.bottom, fill: "transparent" }, svg);
    const cursor = el("line", { class: "grid-line", y1: pad.top, y2: height - pad.bottom, visibility: "hidden" }, svg);
    overlay.addEventListener("mousemove", (event) => {
      const box = svg.getBoundingClientRect();
      const px = ((event.clientX - box.left) / box.width) * width;
      let best = points[0];
      points.forEach((p) => {
        if (Math.abs(x(p.t.getTime()) - px) < Math.abs(x(best.t.getTime()) - px)) best = p;
      });
      const cx = x(best.t.getTime());
      cursor.setAttribute("x1", cx);
      cursor.setAttribute("x2", cx);
      cursor.setAttribute("visibility", "visible");
      tip.hidden = false;
      tip.textContent = `${best.v} ${info.unit} · ${formatStamp(best.t)}`;
      tip.style.left = `${(cx / width) * box.width + 12}px`;
      tip.style.top = `${(y(best.v) / height) * box.height + 8}px`;
    });
    overlay.addEventListener("mouseleave", () => {
      tip.hidden = true;
      cursor.setAttribute("visibility", "hidden");
    });

    const summary = root.querySelector("[data-chart-summary]");
    if (summary) {
      const inRange = points.filter((p) => p.v >= low && p.v <= high).length;
      summary.textContent = `${points.length} readings, ${Math.round((inRange / points.length) * 100)}% in the normal range (${low}–${high} ${info.unit})`;
    }
  }

  function initCharts() {
    document.querySelectorAll("[data-chart]").forEach((root) => {
      const source = document.getElementById(root.dataset.chart);
      if (!source) return;
      const data = JSON.parse(source.textContent);
      const state = { metric: root.dataset.metric || "heart_rate", days: Number(root.dataset.days || 30) };
      const render = () => drawChart(root, data, state.metric, state.days);

      root.querySelectorAll("[data-metric]").forEach((button) => {
        button.addEventListener("click", () => {
          state.metric = button.dataset.metric;
          root.querySelectorAll("[data-metric]").forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
          render();
        });
      });
      root.querySelectorAll("[data-days]").forEach((button) => {
        button.addEventListener("click", () => {
          state.days = Number(button.dataset.days);
          root.querySelectorAll("[data-days]").forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
          render();
        });
      });
      let timer;
      window.addEventListener("resize", () => {
        clearTimeout(timer);
        timer = setTimeout(render, 120);
      });
      render();
    });
  }

  function initRoleSwitch() {
    const form = document.querySelector("[data-register]");
    if (!form) return;
    const update = () => {
      const role = form.querySelector('input[name="role"]:checked');
      form.querySelectorAll("[data-for-role]").forEach((section) => {
        const show = role && section.dataset.forRole === role.value;
        section.hidden = !show;
        section.querySelectorAll("input, select, textarea").forEach((input) => (input.disabled = !show));
      });
    };
    form.querySelectorAll('input[name="role"]').forEach((input) => input.addEventListener("change", update));
    update();
  }

  function initNav() {
    const toggle = document.querySelector("[data-nav-toggle]");
    if (!toggle) return;
    toggle.addEventListener("click", () => {
      const open = document.body.classList.toggle("nav-open");
      toggle.setAttribute("aria-expanded", String(open));
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") document.body.classList.remove("nav-open");
    });
    document.addEventListener("click", (event) => {
      if (document.body.classList.contains("nav-open") && !event.target.closest(".sidebar") && !event.target.closest("[data-nav-toggle]")) {
        document.body.classList.remove("nav-open");
      }
    });
  }

  function initConfirm() {
    document.querySelectorAll("form[data-confirm]").forEach((form) => {
      form.addEventListener("submit", (event) => {
        if (!window.confirm(form.dataset.confirm)) event.preventDefault();
      });
    });
  }

  function initCopy() {
    document.querySelectorAll("[data-copy]").forEach((button) => {
      button.addEventListener("click", async () => {
        const target = document.getElementById(button.dataset.copy);
        try {
          await navigator.clipboard.writeText(target.value || target.textContent);
          const original = button.textContent;
          button.textContent = "Copied";
          setTimeout(() => (button.textContent = original), 1600);
        } catch (error) {
          target.select && target.select();
        }
      });
    });
  }

  function initSubmitOnce() {
    document.querySelectorAll("form[method='post'], form[method='POST']").forEach((form) => {
      form.addEventListener("submit", (event) => {
        if (event.defaultPrevented) return;
        const button = form.querySelector("button[type='submit']:not([name])");
        if (button) setTimeout(() => (button.disabled = true), 0);
      });
    });
  }

  function initDismiss() {
    document.querySelectorAll(".messages .alert-success").forEach((alert) => {
      setTimeout(() => {
        alert.style.transition = "opacity 0.4s";
        alert.style.opacity = "0";
        setTimeout(() => alert.remove(), 400);
      }, 6000);
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initCharts();
    initRoleSwitch();
    initNav();
    initConfirm();
    initCopy();
    initSubmitOnce();
    initDismiss();
  });
})();
