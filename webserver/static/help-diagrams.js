"use strict";

// All values and maps in these figures are schematic examples.
const drawHelpDiagram = (() => {
  const ink = "#163452";
  const muted = "#4c6580";
  const gridLine = "#d4e1ef";
  const blue = "#1461a9";
  const teal = "#087d7b";
  const orange = "#b76113";
  const colors = [blue, teal, orange];
  const raster = ["#eef5fc", "#d9eafb", "#b8d8f6", "#85baec", "#458bcf", "#2475bb"];

  function text(ctx, value, x, y, {align = "left", size = 12, color = ink, bold = false, width = 300} = {}) {
    ctx.fillStyle = color;
    ctx.font = `${bold ? "600" : "400"} ${size}px system-ui, sans-serif`;
    ctx.textAlign = align;
    ctx.fillText(value, x, y, width);
  }

  function line(ctx, x0, y0, x1, y1, color = gridLine) {
    ctx.beginPath();
    ctx.strokeStyle = color;
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.stroke();
  }

  function box(ctx, x, y, width, height, color, border = gridLine) {
    ctx.beginPath();
    ctx.roundRect(x, y, width, height, 5);
    ctx.fillStyle = color;
    ctx.fill();
    ctx.strokeStyle = border;
    ctx.stroke();
  }

  function flow(ctx, labels) {
    const gap = 24;
    const width = (344 - gap * (labels.length - 1)) / labels.length;
    labels.forEach((label, index) => {
      const x = 8 + index * (width + gap);
      box(ctx, x, 45, width, 54, index === labels.length - 1 ? "#e3f3f1" : "#ffffff");
      text(ctx, label, x + width / 2, 77, {align: "center", bold: true, width: width - 12});
      if (index) {
        line(ctx, x - 18, 72, x - 6, 72, blue);
        line(ctx, x - 11, 68, x - 6, 72, blue);
        line(ctx, x - 11, 76, x - 6, 72, blue);
      }
    });
  }

  function timeline(ctx, labels, count, first, last) {
    const step = 320 / count;
    text(ctx, labels[0], 20, 32, {bold: true});
    for (let i = 0; i < count; i++) {
      const selected = i >= first && i < last;
      box(ctx, 20 + i * step + 2, 50, step - 4, 33, selected ? "#b8d8f6" : "#ffffff");
    }
    const left = 20 + first * step;
    const right = 20 + last * step;
    line(ctx, left, 92, right, 92, blue);
    line(ctx, left, 88, left, 96, blue);
    line(ctx, right, 88, right, 96, blue);
    text(ctx, labels[1], (left + right) / 2, 111, {align: "center", width: 215});
    if (labels[2]) text(ctx, labels[2], 340, 133, {align: "right", color: muted});
  }

  function infiltrationWorkflow(ctx, labels) {
    const arrow = (x0, y0, x1, y1) => {
      line(ctx, x0, y0, x1, y1, blue);
      const angle = Math.atan2(y1 - y0, x1 - x0);
      for (const offset of [-.6, .6]) line(ctx, x1 - 5 * Math.cos(angle + offset), y1 - 5 * Math.sin(angle + offset), x1, y1, blue);
    };
    for (let i = 0; i < 3; i++) {
      const x = 8 + i * 120;
      box(ctx, x, 6, 104, 28, "#fff");
      text(ctx, labels[i], x + 52, 24, {align: "center", size: 11, bold: true, width: 96});
      arrow(x + 52, 34, x + 52, 49);
      box(ctx, x, 51, 104, 27, "#eef5fc", blue);
      text(ctx, labels[i + 3], x + 52, 69, {align: "center", size: 11, width: 96});
      line(ctx, x + 52, 78, x + 52, 88, blue);
    }
    // Soil-derived suction also contributes to A, alongside assumed moisture.
    arrow(100, 34, 147, 49);
    line(ctx, 60, 88, 300, 88, blue);
    arrow(162, 88, 162, 101);
    [[8, 78, labels[6]], [110, 104, labels[7]], [238, 114, labels[8]]].forEach(([x, width, label], i) => {
      box(ctx, x, 103, width, 30, i === 0 ? "#fff" : "#e3f3f1");
      text(ctx, label, x + width / 2, 122, {align: "center", size: 11, bold: true, width: width - 8});
    });
    arrow(86, 118, 108, 118);
    arrow(214, 118, 236, 118);
  }

  function plot(ctx, labels, language, {series, bars = false, max, ticks = [], highlight, points, groupTicks = false}) {
    const [yLabel, xLabel, ...legend] = labels;
    const left = 37, right = 342, top = 33, bottom = 102;
    const height = bottom - top;
    const limit = max || Math.max(...series.flat().filter(Number.isFinite));
    const number = new Intl.NumberFormat(language, {maximumFractionDigits: 2});
    if (highlight) {
      ctx.fillStyle = "#e3eefb";
      ctx.fillRect(left + highlight[0] * (right - left), top, highlight[1] * (right - left), height);
    }
    text(ctx, yLabel, left, 18, {bold: true});
    for (const fraction of [0, .5, 1]) {
      const y = bottom - fraction * height;
      line(ctx, left, y, right, y);
      text(ctx, number.format(limit * fraction), left - 6, y + 4, {align: "right", size: 10, color: muted});
    }
    const count = series[0].length;
    series.forEach((values, index) => {
      ctx.strokeStyle = colors[index];
      ctx.fillStyle = colors[index];
      ctx.lineWidth = 2;
      if (bars) {
        const group = (right - left) / count;
        const width = (group - 12) / series.length;
        values.forEach((value, i) => {
          const h = value / limit * height;
          ctx.fillRect(left + 6 + group * i + width * index, bottom - h, width - 1, h);
        });
      } else if (index === points) {
        values.forEach((value, i) => circle(ctx, left + (right - left) * i / (count - 1),
                                              bottom - value / limit * height, colors[index], 3.5));
      } else {
        ctx.beginPath();
        let previous = false;
        values.forEach((value, i) => {
          if (value === null) {
            previous = false;
            return;
          }
          const x = left + (right - left) * i / (count - 1);
          const y = bottom - value / limit * height;
          if (previous) ctx.lineTo(x, y); else ctx.moveTo(x, y);
          previous = true;
        });
        ctx.stroke();
      }
      ctx.lineWidth = 1;
    });
    ticks.forEach((label, index) => {
      const position = groupTicks ? (index + .5) / ticks.length : index / (ticks.length - 1);
      const x = left + (right - left) * position;
      text(ctx, label, x, 114, {align: "center", color: muted, size: 10, width: 62});
    });
    text(ctx, xLabel, right, 130, {align: "right", color: muted, width: 110});
    legend.forEach((label, index) => {
      const x = 26 + index * 89;
      line(ctx, x, 126, x + 12, 126, colors[index]);
      text(ctx, label, x + 16, 130, {size: 10, width: 70});
    });
  }

  function circle(ctx, x, y, fill, size) {
    ctx.beginPath();
    ctx.arc(x, y, size, 0, 2 * Math.PI);
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.strokeStyle = "#fff";
    ctx.stroke();
  }

  function maps(ctx, labels, panels) {
    const width = 340 / panels.length;
    panels.forEach((rows, index) => {
      const columns = rows[0].length;
      const size = Math.min(20, 82 / rows.length, (width - 18) / columns);
      const center = 10 + width * (index + .5);
      const left = center - columns * size / 2;
      text(ctx, labels[index], center, 26, {align: "center", bold: true, width: width - 5});
      rows.forEach((row, i) => {
        [...row].forEach((value, j) => {
          const x = left + j * size, y = 41 + i * size;
          ctx.fillStyle = raster[Number(value)] || (value === "s" ? "#d9eafb" : "#ffffff");
          ctx.fillRect(x, y, size, size);
          ctx.strokeStyle = gridLine;
          ctx.strokeRect(x, y, size, size);
          if ("snog".includes(value)) {
            const fill = {s: blue, n: "#788ba1", o: orange, g: teal}[value];
            circle(ctx, x + size / 2, y + size / 2, fill, value === "o" ? 5 : 4);
          }
        });
      });
    });
    if (labels[panels.length]) {
      text(ctx, labels[panels.length], 180, 138, {align: "center", color: muted, width: 328, size: 11});
    }
  }

  function triangles(ctx, labels) {
    const left = 22, top = 41, width = 145, height = 66;
    const vertex = [left + 84, top + height];
    ctx.fillStyle = raster[3];
    ctx.fillRect(left, top, width, height);
    ctx.beginPath();
    ctx.moveTo(left, top);
    ctx.lineTo(left + width, top);
    ctx.lineTo(...vertex);
    ctx.closePath();
    ctx.fillStyle = raster[5];
    ctx.fill();
    for (let i = 0; i <= 8; i++) line(ctx, left + i * width / 8, top, left + i * width / 8, top + height);
    for (let i = 0; i <= 4; i++) line(ctx, left, top + i * height / 4, left + width, top + i * height / 4);
    line(ctx, left, top, ...vertex, ink);
    line(ctx, left + width, top, ...vertex, ink);
    text(ctx, labels[0], left, 26, {bold: true, width});
    text(ctx, labels[1], 194, 54, {bold: true, width: 151});
    text(ctx, labels[2], 194, 78, {color: muted, width: 151});
    text(ctx, labels[3], 194, 101, {color: muted, width: 151});
  }

  function mapOpacity(ctx, labels, setting) {
    labels.forEach((label, i) => {
      const x = 19 + i * 171;
      text(ctx, label, x, 27, {bold: true, width: 151});
      box(ctx, x, 40, 151, 77, "#fff");
      ctx.globalAlpha = setting === "base" && i === 0 ? .25 : 1;
      for (let j = 0; j < 5; j++) {
        ctx.beginPath();
        ctx.strokeStyle = j === 2 ? "#68a0ae" : "#9caa85";
        ctx.moveTo(x + 5, 48 + j * 13);
        ctx.bezierCurveTo(x + 60, 38 + j * 13, x + 72, 81 + j * 6, x + 146, 52 + j * 13);
        ctx.stroke();
      }
      ctx.globalAlpha = setting === "overlay" && i === 0 ? .22 : .64;
      ctx.beginPath();
      ctx.moveTo(x + 22, 85);
      ctx.lineTo(x + 59, 52);
      ctx.lineTo(x + 114, 64);
      ctx.lineTo(x + 129, 100);
      ctx.lineTo(x + 62, 108);
      ctx.closePath();
      ctx.fillStyle = blue;
      ctx.fill();
      ctx.globalAlpha = 1;
    });
  }

  const sourceMap = ["..s....", ".......", ".s...s.", "...o...", ".....s."];
  const field = ["11122", "11342", "12453", "12332"];
  const smooth = ["11222", "12332", "13443", "12433"];
  const pulse = [[20, 20, 20, 0, 0, 0]];
  const hyeto = [0, 1, 2, 4, 2, 1, 0];
  const hydro = [0, 0, 1, 3, 5, 4, 2];
  const distances = [1, 2, 3, 4, 5, 6];
  const powers = [1, 2, 4].map(power => distances.map(distance => 1 / distance ** power));
  const lags = [0, ...distances];
  const variograms = [
    lags.map(h => 1 - Math.exp(-h / 1.1)),
    lags.map(h => h < 4 ? 1.5 * (h / 4) - .5 * (h / 4) ** 3 : 1),
  ];
  const flows = new Set([
    "language", "release-reason", "fetch", "model", "method", "rainfall-product", "device",
    "standard-prepare", "standard-run", "event-prepare", "recipe-check", "run-start", "run-actions",
    "data-tasks", "task-sensor-fetch", "task-derive-stage", "task-init-assignment", "task-sync-icon", "task-operational-forecast",
    "catchment-prepare", "catchment-release",
  ]);
  const timelines = {
    "event-start": [8, 2, 8], "event-end": [8, 0, 6], "event-frame": [8, 3, 4],
    "first-interval": [8, 3, 7], "interval-count": [8, 2, 6], "result-frame": [8, 5, 6],
  };
  const mapData = {
    "infiltration-saturated-conductivity": [["1155", "2235", "2235"]],
    "infiltration-suction-deficit": [["1255", "2334", "2234"]],
    "infiltration-impervious-fraction": [["0000", "0330", "0050"]],
    catchment: [["..11...", ".1121..", "112321.", ".11121.", ".....o."]],
    "source-stations": [sourceMap, smooth],
    "source-radar": [["113", "244", "234"], field],
    "method-nearest-station": [["s11222", "111222", "113322", "13333s", "33s333"]],
    "method-nearest-radar": [["111333", "111333", "111333", "222444", "222444"]],
    "method-idw": [["23321", "23543", "23432", "12321"]],
    "method-ordinary-kriging": [sourceMap, smooth],
    "method-bilinear": [["113", "244", "234"], smooth],
    neighbours: [["..s...n", ".......", "..s..s.", "...o...", ".n....n"]],
    radius: [["n.111.n", ".11s11.", ".1so11.", ".111s1.", "n.111.n"]],
    "rain-pattern": [["1104", "2305", "0143"], ["2222", "2222", "2222"]],
    "result-layer": [field, ["00000", "00210", "01330", "00010"], ["..1..", "..2..", "...3.", "...5."]],
  };
  const plots = {
    "method-ked": {series: [[0, .8, 1.45, 2.2, 3.1, 3.8], [.4, .6, 1.8, 1.9, 3.4, 3.4]], max: 4, points: 1},
    power: {series: powers, max: 1},
    variogram: {series: variograms, max: 1},
    "rainfall-compare": {series: [hyeto, [1, 1, 3, 3, 2, 0, 0]], bars: true, max: 4},
    "cross-validation": {series: [[1, 3, 2], [1, 2.4, 2.3]], bars: true, max: 4},
    intensity: {series: pulse, bars: true, max: 20, ticks: ["0", "30", "60"]},
    "rain-duration": {series: pulse, bars: true, max: 20, ticks: ["0", "30", "60"], highlight: [0, .5]},
    "dry-duration": {series: pulse, bars: true, max: 20, ticks: ["0", "30", "60"], highlight: [.5, .5]},
    infiltration: {series: [[12, 5, 7]], bars: true, max: 12, groupTicks: true},
    dtmax: {series: [[.25, .25, .25, .25, .25, .25], [.25, .2, .14, .21, .22, .25]], max: .25},
    "run-compare": {series: [hydro, [0, 0, 2, 5, 4, 2, 1]], max: 5},
    variable: {series: [[2, 2.6, 2.4, null, 2, 1.4, 1.8]], max: 3},
  };

  return (canvas, topic, labels, language) => {
    const ctx = canvas.getContext("2d");
    ctx.setTransform(2, 0, 0, 2, 0, 0);
    ctx.clearRect(0, 0, 360, 144);
    if (["infiltration-method", "infiltration-maps"].includes(topic)) infiltrationWorkflow(ctx, labels);
    else if (flows.has(topic)) flow(ctx, labels);
    else if (timelines[topic]) timeline(ctx, labels, ...timelines[topic]);
    else if (mapData[topic]) maps(ctx, labels, mapData[topic]);
    else if (plots[topic]) {
      const data = plots[topic];
      const ticks = topic === "power" ? ["1", language === "de" ? "3,5" : "3.5", "6"] : data.ticks;
      if (topic === "infiltration") plot(ctx, labels.slice(0, 2), language, {...data, ticks: labels.slice(2)});
      else plot(ctx, labels, language, {...data, ticks});
    } else if (["source-icon-archive", "source-icon-openmeteo", "method-triangle"].includes(topic)) {
      triangles(ctx, labels);
    } else if (topic === "basemap" || topic.endsWith("-opacity")) {
      mapOpacity(ctx, labels, topic === "overlay-opacity" ? "overlay" : "base");
    } else {
      throw new Error(`No diagram for ${topic}`);
    }
  };
})();
